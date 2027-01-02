"use client";

import { Clock, Database, Lock, Rows3, ShieldAlert } from "lucide-react";

import {
  Badge,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui";
import {
  formatDurationMs,
  formatResultCell,
} from "@/lib/backend/query-validation";
import type { QueryExecutionPayloadDTO } from "@/lib/backend/types";
import { cn } from "@/lib/utils";

export interface QueryResultsTableProps {
  readonly execution: QueryExecutionPayloadDTO;
}

export function QueryResultsTable({ execution }: QueryResultsTableProps) {
  const { columns, rows, metadata, masked_columns } = execution;
  const maskedLookup = new Set(
    masked_columns.map((col) => col.trim().toLowerCase()),
  );
  const hasRows = execution.status === "succeeded" && rows.length > 0;

  return (
    <Card className="overflow-hidden">
      <CardHeader className="flex-col gap-3 border-b border-border bg-elevated/40 pb-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <CardTitle>Query Results</CardTitle>
            <Badge variant={hasRows ? "success" : "neutral"}>
              {metadata.row_count} {metadata.row_count === 1 ? "row" : "rows"}
            </Badge>
            {metadata.truncated ? (
              <Badge variant="warning">
                Truncated at {metadata.max_rows} rows
              </Badge>
            ) : null}
          </div>
          {metadata.read_only_enforced ? (
            <Badge variant="neutral">
              <Lock className="h-3 w-3" aria-hidden="true" />
              Read-only enforced
            </Badge>
          ) : null}
        </div>

        <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-xs text-secondary">
          <span className="inline-flex items-center gap-1.5">
            <Clock className="h-3.5 w-3.5 text-muted" aria-hidden="true" />
            {formatDurationMs(metadata.duration_ms)}
          </span>
          <span className="inline-flex items-center gap-1.5">
            <Database className="h-3.5 w-3.5 text-muted" aria-hidden="true" />
            <span className="font-mono">
              {metadata.database_name}.{metadata.schema_name}
            </span>
          </span>
          <span className="inline-flex items-center gap-1.5">
            <Rows3 className="h-3.5 w-3.5 text-muted" aria-hidden="true" />
            Row limit: {metadata.max_rows}
          </span>
          <span className="text-muted">Timeout: {metadata.timeout_ms} ms</span>
        </div>

        {masked_columns.length > 0 ? (
          <div className="flex flex-wrap items-center gap-2 text-xs text-secondary">
            <span className="inline-flex items-center gap-1 font-medium text-muted">
              <ShieldAlert className="h-3.5 w-3.5" aria-hidden="true" />
              Masked columns:
            </span>
            {masked_columns.map((col) => (
              <Badge key={col} variant="neutral" className="font-mono">
                {col}
              </Badge>
            ))}
          </div>
        ) : null}
      </CardHeader>

      <CardContent className="pt-5">
        {!hasRows ? (
          <div className="flex flex-col items-center gap-2 rounded-lg border border-dashed border-border bg-elevated/30 px-4 py-10 text-center">
            <p className="text-sm font-medium text-foreground">
              No matching rows returned
            </p>
            <CardDescription className="max-w-md">
              The generated SQL ran successfully against{" "}
              <span className="font-mono text-foreground">
                {metadata.database_name}.{metadata.schema_name}
              </span>
              , but returned 0 rows.
            </CardDescription>
          </div>
        ) : columns.length === 0 ? (
          <p className="text-sm text-secondary">
            The backend returned {rows.length} row(s) without column metadata.
          </p>
        ) : (
          <div className="max-h-[520px] w-full overflow-auto rounded-lg border border-border">
            <table className="w-full border-collapse text-left text-sm">
              <caption className="sr-only">
                Query execution results returning {metadata.row_count}{" "}
                {metadata.row_count === 1 ? "row" : "rows"} across{" "}
                {columns.length}{" "}
                {columns.length === 1 ? "column" : "columns"}
              </caption>
              <thead className="sticky top-0 z-10 bg-elevated">
                <tr className="border-b border-border">
                  {columns.map((col, colIdx) => {
                    const isMasked = maskedLookup.has(
                      col.name.trim().toLowerCase(),
                    );
                    return (
                      <th
                        key={`${col.name}-${colIdx}`}
                        scope="col"
                        className="px-4 py-2.5 align-bottom font-medium whitespace-nowrap text-foreground"
                      >
                        <div className="flex flex-col gap-0.5">
                          <span className="font-mono text-xs font-semibold">
                            {col.name}
                          </span>
                          <span className="flex items-center gap-1.5 font-mono text-[10px] font-normal text-muted">
                            {col.data_type ?? "value"}
                            {isMasked ? " · masked" : ""}
                          </span>
                        </div>
                      </th>
                    );
                  })}
                </tr>
              </thead>
              <tbody className="divide-y divide-border/70 bg-surface">
                {rows.map((row, rowIdx) => (
                  <tr
                    key={`row-${rowIdx}`}
                    className="transition-colors hover:bg-elevated/40"
                  >
                    {columns.map((col, colIdx) => {
                      const isMasked = maskedLookup.has(
                        col.name.trim().toLowerCase(),
                      );
                      const cell = formatResultCell(row[colIdx], isMasked);
                      return (
                        <td
                          key={`cell-${rowIdx}-${colIdx}`}
                          title={cell.title}
                          className={cn(
                            "max-w-[360px] px-4 py-2.5 text-xs whitespace-nowrap",
                            cell.kind === "number"
                              ? "text-right font-mono tabular-nums text-foreground"
                              : cell.kind === "boolean"
                                ? "font-mono text-foreground"
                                : cell.kind === "date"
                                  ? "text-secondary"
                                  : "text-foreground",
                          )}
                        >
                          {cell.kind === "null" ? (
                            <span className="inline-block rounded bg-elevated px-1.5 py-0.5 font-mono text-[11px] italic text-muted">
                              NULL
                            </span>
                          ) : cell.kind === "redacted" ? (
                            <span className="inline-block rounded border border-accent-border bg-accent-soft px-1.5 py-0.5 font-mono text-[11px] text-accent">
                              [REDACTED]
                            </span>
                          ) : (
                            <span className="block truncate">{cell.text}</span>
                          )}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
