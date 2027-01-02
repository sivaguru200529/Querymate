import { Database, Info, Sparkles } from "lucide-react";

import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Textarea,
} from "@/components/ui";

export function WorkspacePreview() {
  return (
    <section aria-labelledby="workspace-preview-heading" className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2
          id="workspace-preview-heading"
          className="text-lg font-semibold tracking-tight text-foreground"
        >
          Query Workspace Preview
        </h2>
        <Badge variant="accent">
          <Database className="h-3 w-3" aria-hidden="true" />
          PostgreSQL
        </Badge>
      </div>

      <Card className="overflow-hidden">
        <CardHeader className="border-b border-border bg-elevated/40 pb-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <CardTitle>Ask a question in plain English</CardTitle>
              <CardDescription className="mt-1">
                Visual entry point for the upcoming NL-to-SQL workspace.
              </CardDescription>
            </div>
            <Badge variant="warning">Preview Only</Badge>
          </div>
        </CardHeader>

        <CardContent className="flex flex-col gap-4 pt-5">
          <div className="flex flex-col gap-2">
            <label
              htmlFor="workspace-preview-question"
              className="text-xs font-medium text-secondary"
            >
              Natural-language prompt
            </label>
            <Textarea
              id="workspace-preview-question"
              rows={3}
              disabled
              placeholder="e.g., Show the top 5 customers by total spending excluding cancelled orders."
              className="font-sans"
            />
          </div>

          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex items-start gap-2 text-xs leading-relaxed text-muted">
              <Info className="mt-0.5 h-4 w-4 shrink-0 text-accent" aria-hidden="true" />
              <span>
                Query generation and read-only execution will be enabled once
                BFF integration and workspace wiring land in Stages 3–4.
              </span>
            </div>

            <Button variant="primary" disabled className="w-full sm:w-auto">
              <Sparkles className="h-4 w-4" aria-hidden="true" />
              Generate SQL
            </Button>
          </div>
        </CardContent>
      </Card>
    </section>
  );
}
