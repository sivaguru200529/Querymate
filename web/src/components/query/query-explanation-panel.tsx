"use client";

import { AlertTriangle, Sparkles } from "lucide-react";

import {
  Badge,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui";
import type { ResultExplanationDTO } from "@/lib/backend/types";

export interface QueryExplanationPanelProps {
  readonly explanation: ResultExplanationDTO | null;
}

export function QueryExplanationPanel({
  explanation,
}: QueryExplanationPanelProps) {
  if (!explanation) {
    return null;
  }

  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-start justify-between gap-3 pb-4">
        <div className="flex flex-col gap-1">
          <div className="flex flex-wrap items-center gap-2">
            <CardTitle className="flex items-center gap-2">
              <Sparkles className="h-4 w-4 text-accent" aria-hidden="true" />
              Result Explanation
            </CardTitle>
            {explanation.status === "explained" ? (
              <Badge variant="accent">AI summary</Badge>
            ) : explanation.status === "empty_result" ? (
              <Badge variant="neutral">Empty result</Badge>
            ) : explanation.status === "skipped" ? (
              <Badge variant="neutral">Skipped</Badge>
            ) : (
              <Badge variant="warning">Unavailable</Badge>
            )}
          </div>
          {explanation.model ? (
            <CardDescription className="font-mono text-xs">
              Model: {explanation.model}
            </CardDescription>
          ) : null}
        </div>
      </CardHeader>

      <CardContent className="flex flex-col gap-3">
        {explanation.status === "skipped" ? (
          <p className="text-sm text-secondary">
            Result explanation was skipped for this query request.
          </p>
        ) : explanation.status === "unavailable" ? (
          <div
            role="note"
            className="flex items-start gap-2.5 rounded-lg border border-warning-border bg-warning-soft px-3.5 py-2.5 text-sm text-warning"
          >
            <AlertTriangle
              className="mt-0.5 h-4 w-4 shrink-0"
              aria-hidden="true"
            />
            <span>
              {explanation.error_message ??
                "Result explanation is unavailable right now. Your query results remain intact above."}
            </span>
          </div>
        ) : (
          <>
            {explanation.summary ? (
              <p className="text-sm leading-relaxed whitespace-pre-line text-foreground">
                {explanation.summary}
              </p>
            ) : null}

            {explanation.key_observations.length > 0 ? (
              <div className="flex flex-col gap-1.5">
                <span className="text-xs font-medium tracking-wider text-muted uppercase">
                  Key observations
                </span>
                <ul className="list-disc space-y-1.5 pl-5 text-sm leading-relaxed text-secondary">
                  {explanation.key_observations.map((obs, idx) => (
                    <li key={`${idx}-${obs.slice(0, 24)}`}>{obs}</li>
                  ))}
                </ul>
              </div>
            ) : null}

            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-border pt-3 text-xs text-muted">
              <span>Rows shared with AI: {explanation.rows_provided_to_llm}</span>
              {explanation.was_truncated_for_llm ? (
                <span className="text-warning">
                  Sample truncated before explanation
                </span>
              ) : null}
              {explanation.masked_columns.length > 0 ? (
                <span>
                  Masked for AI: {explanation.masked_columns.join(", ")}
                </span>
              ) : null}
              {explanation.usage_metadata?.total_tokens !== null &&
              explanation.usage_metadata?.total_tokens !== undefined ? (
                <span>
                  Tokens: {explanation.usage_metadata.total_tokens}
                </span>
              ) : null}
            </div>
          </>
        )}
      </CardContent>
    </Card>
  );
}
