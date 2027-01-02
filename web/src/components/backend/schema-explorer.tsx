"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  AlertCircle,
  ChevronDown,
  ChevronRight,
  Database,
  GitBranch,
  KeyRound,
  RefreshCw,
  Table2,
} from "lucide-react";

import { useAuth } from "@/components/auth/auth-provider";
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
  fetchBackendSchema,
  type BffErrorInfo,
} from "@/lib/backend/browser-client";
import type { SchemaResponseDTO } from "@/lib/backend/types";

export interface SchemaExplorerProps {
  mode: "schema" | "tables";
}

function formatIntrospectedAt(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return iso;
  }
  return date.toLocaleString([], {
    dateStyle: "medium",
    timeStyle: "short",
  });
}

export function SchemaExplorer({ mode }: SchemaExplorerProps) {
  const { status: authStatus, markUnauthenticated } = useAuth();
  const [schemaNameInput, setSchemaNameInput] = useState("");
  const [appliedSchemaName, setAppliedSchemaName] = useState<string | undefined>(
    undefined,
  );
  const [schema, setSchema] = useState<SchemaResponseDTO | null>(null);
  const [error, setError] = useState<BffErrorInfo | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [expandedTables, setExpandedTables] = useState<Set<string>>(
    () => new Set(),
  );

  const loadSchema = useCallback(
    async (options: { schemaName?: string; refresh?: boolean } = {}) => {
      setIsLoading(true);
      setError(null);
      const result = await fetchBackendSchema({
        schemaName: options.schemaName,
        refresh: options.refresh,
      });
      setIsLoading(false);

      if (result.ok) {
        setSchema(result.data);
        setError(null);
        if (result.data.tables.length > 0 && mode === "tables") {
          setExpandedTables(
            new Set(result.data.tables.map((t) => t.table_name)),
          );
        }
        return;
      }

      if (result.error.status === 401) {
        setSchema(null);
        setError(result.error);
        markUnauthenticated();
        return;
      }

      setError(result.error);
    },
    [markUnauthenticated, mode],
  );

  useEffect(() => {
    if (authStatus !== "authenticated") {
      return;
    }
    let active = true;
    fetchBackendSchema({ schemaName: appliedSchemaName, refresh: false })
      .then((result) => {
        if (!active) {
          return;
        }
        setIsLoading(false);
        if (result.ok) {
          setSchema(result.data);
          setError(null);
          if (result.data.tables.length > 0 && mode === "tables") {
            setExpandedTables(
              new Set(result.data.tables.map((t) => t.table_name)),
            );
          }
          return;
        }
        if (result.error.status === 401) {
          setSchema(null);
          setError(result.error);
          markUnauthenticated();
          return;
        }
        setError(result.error);
      })
      .catch(() => {
        if (!active) {
          return;
        }
        setIsLoading(false);
        setError({
          status: 503,
          code: "BACKEND_UNAVAILABLE",
          message: "Unable to load schema metadata right now.",
        });
      });
    return () => {
      active = false;
    };
  }, [authStatus, appliedSchemaName, markUnauthenticated, mode]);

  function handleFilterSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const cleaned = schemaNameInput.trim();
    const nextSchema = cleaned.length > 0 ? cleaned : undefined;
    if (nextSchema === appliedSchemaName) {
      void loadSchema({ schemaName: nextSchema, refresh: false });
      return;
    }
    setAppliedSchemaName(nextSchema);
    setIsLoading(true);
  }

  function toggleTable(tableName: string) {
    setExpandedTables((prev) => {
      const next = new Set(prev);
      if (next.has(tableName)) {
        next.delete(tableName);
      } else {
        next.add(tableName);
      }
      return next;
    });
  }

  const pageTitle = mode === "schema" ? "Database Schema" : "Tables";
  const pageDescription =
    mode === "schema"
      ? "Sanitized structural PostgreSQL metadata retrieved read-only through the Next.js BFF (omits column defaults, comments, and indexes)."
      : "Table directory and column specifications retrieved from the live backend schema endpoint.";

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <Badge variant="accent">Read-Only BFF</Badge>
          {schema ? (
            <Badge variant="neutral">
              {schema.dialect} · {schema.schema_name}
            </Badge>
          ) : null}
        </div>
        <h1 className="text-2xl font-semibold tracking-tight text-foreground sm:text-3xl">
          {pageTitle}
        </h1>
        <p className="max-w-2xl text-sm leading-relaxed text-secondary">
          {pageDescription}
        </p>
      </div>

      {/* Filter & Refresh Controls */}
      <Card>
        <CardContent className="pt-5">
          <form
            onSubmit={handleFilterSubmit}
            className="flex flex-col gap-3 sm:flex-row sm:items-end"
          >
            <div className="flex min-w-0 flex-1 flex-col gap-1.5">
              <label
                htmlFor="schema-name-filter"
                className="text-xs font-medium text-secondary"
              >
                Schema name (optional)
              </label>
              <Input
                id="schema-name-filter"
                value={schemaNameInput}
                onChange={(event) => setSchemaNameInput(event.target.value)}
                placeholder="Default schema (e.g., public)"
                maxLength={128}
                disabled={isLoading}
                className="h-11 sm:h-10"
              />
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <Button
                type="submit"
                variant="secondary"
                disabled={isLoading}
                className="min-h-11 flex-1 sm:min-h-10 sm:flex-none"
              >
                Apply Filter
              </Button>
              <Button
                type="button"
                variant="primary"
                isLoading={isLoading}
                onClick={() =>
                  void loadSchema({
                    schemaName: appliedSchemaName,
                    refresh: true,
                  })
                }
                className="min-h-11 flex-1 sm:min-h-10 sm:flex-none"
              >
                {!isLoading ? (
                  <RefreshCw className="h-4 w-4" aria-hidden="true" />
                ) : null}
                Refresh Schema
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>

      {/* Error State */}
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
            variant="secondary"
            size="sm"
            onClick={() =>
              void loadSchema({
                schemaName: appliedSchemaName,
                refresh: false,
              })
            }
            className="min-h-11 shrink-0 sm:min-h-9"
          >
            Retry
          </Button>
        </div>
      ) : null}

      {/* Loading State */}
      {isLoading && !schema ? (
        <Card>
          <CardContent className="flex flex-col items-center gap-3 py-12 text-center">
            <Spinner size="md" label="Loading database schema" />
            <p className="text-sm text-secondary">
              Loading schema metadata from the backend...
            </p>
          </CardContent>
        </Card>
      ) : null}

      {/* Loaded Schema */}
      {schema ? (
        <>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div className="flex flex-col gap-1 rounded-xl border border-border bg-surface p-4">
              <span className="flex items-center gap-1.5 text-[11px] font-medium tracking-wider text-muted uppercase">
                <Database className="h-3 w-3" aria-hidden="true" />
                Database
              </span>
              <span className="truncate text-sm font-semibold text-foreground">
                {schema.database_name}
              </span>
            </div>

            <div className="flex flex-col gap-1 rounded-xl border border-border bg-surface p-4">
              <span className="flex items-center gap-1.5 text-[11px] font-medium tracking-wider text-muted uppercase">
                <Table2 className="h-3 w-3" aria-hidden="true" />
                Tables
              </span>
              <span className="text-sm font-semibold text-foreground">
                {schema.table_count}
              </span>
            </div>

            <div className="flex flex-col gap-1 rounded-xl border border-border bg-surface p-4">
              <span className="flex items-center gap-1.5 text-[11px] font-medium tracking-wider text-muted uppercase">
                <GitBranch className="h-3 w-3" aria-hidden="true" />
                Relationships
              </span>
              <span className="text-sm font-semibold text-foreground">
                {schema.relationships.length}
              </span>
            </div>
          </div>

          {schema.table_count === 0 ? (
            <Card>
              <CardHeader>
                <CardTitle>No tables found</CardTitle>
                <CardDescription>
                  No tables were returned for schema{" "}
                  <span className="font-mono text-foreground">
                    {schema.schema_name}
                  </span>
                  .
                </CardDescription>
              </CardHeader>
            </Card>
          ) : (
            <div className="flex flex-col gap-3">
              {schema.tables.map((table) => {
                const isExpanded = expandedTables.has(table.table_name);
                return (
                  <Card key={`${table.schema_name}.${table.table_name}`}>
                    <button
                      type="button"
                      aria-expanded={isExpanded}
                      onClick={() => toggleTable(table.table_name)}
                      className="flex min-h-12 w-full cursor-pointer items-center justify-between gap-3 rounded-xl px-5 py-3.5 text-left transition-colors hover:bg-elevated/50"
                    >
                      <div className="flex min-w-0 items-center gap-2.5">
                        {isExpanded ? (
                          <ChevronDown
                            className="h-4 w-4 shrink-0 text-accent"
                            aria-hidden="true"
                          />
                        ) : (
                          <ChevronRight
                            className="h-4 w-4 shrink-0 text-muted"
                            aria-hidden="true"
                          />
                        )}
                        <span className="truncate font-mono text-sm font-semibold text-foreground">
                          {table.table_name}
                        </span>
                      </div>
                      <Badge variant="neutral">
                        {table.columns.length} cols
                      </Badge>
                    </button>

                    {isExpanded ? (
                      <CardContent className="flex flex-col gap-4 border-t border-border pt-4">
                        <div className="overflow-x-auto">
                          <table className="w-full min-w-[440px] border-collapse text-left text-sm">
                            <thead>
                              <tr className="border-b border-border text-xs font-medium tracking-wider text-muted uppercase">
                                <th className="py-2 pr-4">Column</th>
                                <th className="py-2 pr-4">Type</th>
                                <th className="py-2 pr-4">Nullable</th>
                                <th className="py-2">Key</th>
                              </tr>
                            </thead>
                            <tbody>
                              {table.columns.map((col) => (
                                <tr
                                  key={col.name}
                                  className="border-b border-border/60 last:border-b-0"
                                >
                                  <td className="py-2 pr-4 font-mono text-xs font-medium text-foreground">
                                    {col.name}
                                  </td>
                                  <td className="py-2 pr-4 font-mono text-xs text-secondary">
                                    {col.data_type}
                                  </td>
                                  <td className="py-2 pr-4 text-xs text-secondary">
                                    {col.nullable ? "Yes" : "No"}
                                  </td>
                                  <td className="py-2">
                                    <div className="flex flex-wrap gap-1.5">
                                      {col.is_primary_key ? (
                                        <Badge variant="accent">
                                          <KeyRound
                                            className="h-3 w-3"
                                            aria-hidden="true"
                                          />
                                          PK
                                        </Badge>
                                      ) : null}
                                      {col.is_unique && !col.is_primary_key ? (
                                        <Badge variant="neutral">UQ</Badge>
                                      ) : null}
                                    </div>
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>

                        {table.foreign_keys.length > 0 ? (
                          <div className="flex flex-col gap-1.5">
                            <span className="text-xs font-medium text-muted uppercase">
                              Foreign Keys
                            </span>
                            <ul className="flex flex-col gap-1 text-xs text-secondary">
                              {table.foreign_keys.map((fk, idx) => (
                                <li
                                  key={
                                    fk.constraint_name ??
                                    `${table.table_name}-fk-${idx}`
                                  }
                                  className="font-mono"
                                >
                                  ({fk.constrained_columns.join(", ")}) →{" "}
                                  {fk.referred_table}(
                                  {fk.referred_columns.join(", ")})
                                </li>
                              ))}
                            </ul>
                          </div>
                        ) : null}
                      </CardContent>
                    ) : null}
                  </Card>
                );
              })}
            </div>
          )}

          {mode === "schema" && schema.relationships.length > 0 ? (
            <Card>
              <CardHeader>
                <CardTitle>Relationships</CardTitle>
                <CardDescription>
                  Foreign-key relationships discovered in{" "}
                  <span className="font-mono text-foreground">
                    {schema.schema_name}
                  </span>
                  .
                </CardDescription>
              </CardHeader>
              <CardContent>
                <ul className="flex flex-col gap-2 text-xs text-secondary">
                  {schema.relationships.map((rel, idx) => (
                    <li
                      key={rel.constraint_name ?? `rel-${idx}`}
                      className="flex flex-wrap items-center gap-2 font-mono"
                    >
                      <span className="text-foreground">
                        {rel.from_table}({rel.from_columns.join(", ")})
                      </span>
                      <span aria-hidden="true">→</span>
                      <span className="text-foreground">
                        {rel.to_table}({rel.to_columns.join(", ")})
                      </span>
                      <Badge variant="neutral">{rel.relationship_type}</Badge>
                    </li>
                  ))}
                </ul>
              </CardContent>
            </Card>
          ) : null}

          <p className="text-xs text-muted">
            Snapshot introspected: {formatIntrospectedAt(schema.introspected_at)}
          </p>
        </>
      ) : null}
    </div>
  );
}
