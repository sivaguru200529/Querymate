"use client";

import {
  Activity,
  AlertTriangle,
  Database,
  RefreshCw,
  ServerCrash,
  Sparkles,
} from "lucide-react";

import {
  useBackendHealth,
  type HealthDisplayStatus,
} from "@/components/backend/backend-health-provider";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Spinner,
  type BadgeVariant,
} from "@/components/ui";

const STATUS_META: Record<
  HealthDisplayStatus,
  {
    readonly label: string;
    readonly variant: BadgeVariant;
    readonly description: string;
  }
> = {
  idle: {
    label: "Checking status",
    variant: "neutral",
    description: "Waiting to check backend connectivity.",
  },
  loading: {
    label: "Checking status",
    variant: "neutral",
    description: "Checking FastAPI backend and PostgreSQL readiness...",
  },
  connected: {
    label: "Connected",
    variant: "success",
    description: "FastAPI backend is reachable and PostgreSQL is healthy.",
  },
  degraded: {
    label: "AI incomplete",
    variant: "warning",
    description:
      "FastAPI backend and PostgreSQL are healthy, but AI configuration is incomplete.",
  },
  database_unavailable: {
    label: "Database unavailable",
    variant: "error",
    description:
      "FastAPI backend is reachable, but PostgreSQL is currently unavailable.",
  },
  backend_unavailable: {
    label: "Backend unavailable",
    variant: "error",
    description: "Unable to reach the FastAPI backend service.",
  },
  timeout: {
    label: "Connection timed out",
    variant: "warning",
    description:
      "The health request timed out waiting for the backend (cold start or network delay).",
  },
  unavailable: {
    label: "Status unavailable",
    variant: "warning",
    description: "Received an unexpected health response from the backend.",
  },
};

function formatCheckedAt(iso: string | null): string | null {
  if (!iso) {
    return null;
  }
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return null;
  }
  return date.toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

export function BackendStatusCard() {
  const { displayStatus, data, error, lastCheckedAt, refresh } =
    useBackendHealth();
  const meta = STATUS_META[displayStatus];
  const checkedLabel = formatCheckedAt(lastCheckedAt);
  const isLoading = displayStatus === "loading" || displayStatus === "idle";

  return (
    <section
      aria-labelledby="backend-status-heading"
      className="flex flex-col gap-4"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2
          id="backend-status-heading"
          className="text-lg font-semibold tracking-tight text-foreground"
        >
          Backend Connectivity
        </h2>
        {checkedLabel ? (
          <span className="text-xs text-muted">
            Last checked: {checkedLabel}
          </span>
        ) : null}
      </div>

      <Card>
        <CardHeader className="flex-row flex-wrap items-start justify-between gap-4 pb-4">
          <div className="flex min-w-0 flex-col gap-1.5">
            <div className="flex flex-wrap items-center gap-2">
              <CardTitle className="flex items-center gap-2">
                {displayStatus === "backend_unavailable" ? (
                  <ServerCrash
                    className="h-4 w-4 text-error"
                    aria-hidden="true"
                  />
                ) : displayStatus === "database_unavailable" ||
                  displayStatus === "timeout" ||
                  displayStatus === "unavailable" ? (
                  <AlertTriangle
                    className="h-4 w-4 text-warning"
                    aria-hidden="true"
                  />
                ) : (
                  <Activity
                    className="h-4 w-4 text-accent"
                    aria-hidden="true"
                  />
                )}
                FastAPI Backend
              </CardTitle>
              <Badge variant={meta.variant}>{meta.label}</Badge>
            </div>
            <CardDescription>{meta.description}</CardDescription>
          </div>

          <Button
            variant="secondary"
            size="sm"
            isLoading={isLoading}
            onClick={() => void refresh()}
            className="min-h-11 sm:min-h-9"
          >
            {!isLoading ? (
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            ) : null}
            {isLoading ? "Checking..." : "Refresh Status"}
          </Button>
        </CardHeader>

        <CardContent className="flex flex-col gap-4">
          {isLoading && !data ? (
            <div className="flex items-center gap-2 text-sm text-secondary">
              <Spinner size="sm" label="Checking backend connectivity" />
              <span>Contacting /api/backend/health...</span>
            </div>
          ) : null}

          {data ? (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <div className="flex flex-col gap-1 rounded-lg border border-border bg-elevated/60 p-3.5">
                <span className="text-[11px] font-medium tracking-wider text-muted uppercase">
                  Backend API
                </span>
                <span className="text-sm font-semibold text-foreground">
                  Reachable
                </span>
              </div>

              <div className="flex flex-col gap-1 rounded-lg border border-border bg-elevated/60 p-3.5">
                <span className="flex items-center gap-1 text-[11px] font-medium tracking-wider text-muted uppercase">
                  <Database className="h-3 w-3" aria-hidden="true" />
                  PostgreSQL
                </span>
                <span className="text-sm font-semibold text-foreground">
                  {data.database.status === "ok"
                    ? data.database.database
                      ? `Online (${data.database.database})`
                      : "Online"
                    : "Unavailable"}
                </span>
              </div>

              <div className="flex flex-col gap-1 rounded-lg border border-border bg-elevated/60 p-3.5">
                <span className="flex items-center gap-1 text-[11px] font-medium tracking-wider text-muted uppercase">
                  <Sparkles className="h-3 w-3" aria-hidden="true" />
                  AI Model
                </span>
                <span className="truncate text-sm font-semibold text-foreground">
                  {data.llm.apiKeyConfigured
                    ? data.llm.model
                    : "Not configured"}
                </span>
              </div>
            </div>
          ) : null}

          {error && displayStatus !== "connected" && displayStatus !== "degraded" ? (
            <div
              role="alert"
              className="flex flex-col gap-1 rounded-lg border border-error-border bg-error-soft px-3.5 py-2.5 text-sm text-error"
            >
              <span>{error.message}</span>
              {error.requestId ? (
                <span className="font-mono text-xs text-error/80">
                  Reference ID: {error.requestId}
                </span>
              ) : null}
            </div>
          ) : null}
        </CardContent>
      </Card>
    </section>
  );
}
