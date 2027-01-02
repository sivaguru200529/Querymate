"use client";

import { useState } from "react";
import { AlertTriangle, Check, Copy, ShieldCheck } from "lucide-react";

import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui";
import type { QueryValidationSummaryDTO } from "@/lib/backend/types";

export interface QuerySqlPanelProps {
  readonly sql: string | null;
  readonly validation: QueryValidationSummaryDTO | null;
  readonly explanationNote: string | null;
  readonly assumptions: readonly string[];
  readonly warnings: readonly string[];
}

export function QuerySqlPanel({
  sql,
  validation,
  explanationNote,
  assumptions,
  warnings,
}: QuerySqlPanelProps) {
  const [copyState, setCopyState] = useState<"idle" | "copied" | "failed">(
    "idle",
  );

  async function handleCopySql() {
    if (!sql) {
      return;
    }
    try {
      await navigator.clipboard.writeText(sql);
      setCopyState("copied");
    } catch {
      setCopyState("failed");
    }
    window.setTimeout(() => {
      setCopyState("idle");
    }, 2500);
  }

  return (
    <Card className="overflow-hidden">
      <CardHeader className="flex-row flex-wrap items-start justify-between gap-3 border-b border-border bg-elevated/40 pb-4">
        <div className="flex min-w-0 flex-col gap-1.5">
          <div className="flex flex-wrap items-center gap-2">
            <CardTitle>Generated SQL</CardTitle>
            {validation?.is_read_only_ast ? (
              <Badge variant="success">
                <ShieldCheck className="h-3 w-3" aria-hidden="true" />
                Read-only AST
              </Badge>
            ) : null}
            {validation?.is_schema_validated ? (
              <Badge variant="accent">Schema validated</Badge>
            ) : null}
          </div>
          <CardDescription>
            Validated read-only PostgreSQL query produced by the backend.
          </CardDescription>
        </div>

        {sql ? (
          <Button
            type="button"
            variant="secondary"
            size="sm"
            onClick={() => void handleCopySql()}
            className="min-h-11 shrink-0 sm:min-h-9"
          >
            {copyState === "copied" ? (
              <Check className="h-3.5 w-3.5 text-success" aria-hidden="true" />
            ) : (
              <Copy className="h-3.5 w-3.5" aria-hidden="true" />
            )}
            {copyState === "copied"
              ? "Copied SQL"
              : copyState === "failed"
                ? "Copy failed"
                : "Copy SQL"}
          </Button>
        ) : null}
      </CardHeader>

      <CardContent className="flex flex-col gap-4 pt-5">
        <span className="sr-only" aria-live="polite">
          {copyState === "copied"
            ? "SQL copied to clipboard."
            : copyState === "failed"
              ? "Unable to copy SQL to clipboard."
              : ""}
        </span>

        {sql ? (
          <div className="overflow-x-auto rounded-lg border border-border bg-background p-4">
            <pre className="m-0 font-mono text-xs leading-relaxed whitespace-pre text-foreground sm:text-sm">
              <code>{sql}</code>
            </pre>
          </div>
        ) : (
          <p className="text-sm text-muted">
            No SQL statement was returned for this response.
          </p>
        )}

        {validation && validation.referenced_tables.length > 0 ? (
          <div className="flex flex-wrap items-center gap-2 text-xs text-secondary">
            <span className="font-medium text-muted">Referenced tables:</span>
            {validation.referenced_tables.map((table) => (
              <Badge key={table} variant="neutral" className="font-mono">
                {table}
              </Badge>
            ))}
          </div>
        ) : null}

        {explanationNote ? (
          <div className="rounded-lg border border-border bg-elevated/50 px-3.5 py-2.5 text-xs leading-relaxed text-secondary">
            <span className="font-semibold text-foreground">SQL note: </span>
            {explanationNote}
          </div>
        ) : null}

        {assumptions.length > 0 ? (
          <div className="flex flex-col gap-1.5 text-xs text-secondary">
            <span className="font-medium tracking-wider text-muted uppercase">
              Assumptions
            </span>
            <ul className="list-disc space-y-1 pl-5">
              {assumptions.map((item, idx) => (
                <li key={`${idx}-${item.slice(0, 24)}`}>{item}</li>
              ))}
            </ul>
          </div>
        ) : null}

        {warnings.length > 0 ? (
          <div
            role="note"
            className="flex flex-col gap-1.5 rounded-lg border border-warning-border bg-warning-soft px-3.5 py-2.5 text-xs text-warning"
          >
            <div className="flex items-center gap-1.5 font-semibold">
              <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              Warnings
            </div>
            <ul className="list-disc space-y-1 pl-5">
              {warnings.map((warning, idx) => (
                <li key={`${idx}-${warning.slice(0, 24)}`}>{warning}</li>
              ))}
            </ul>
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}
