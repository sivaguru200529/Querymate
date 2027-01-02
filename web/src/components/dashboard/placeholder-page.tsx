import Link from "next/link";
import type { LucideIcon } from "lucide-react";
import { ArrowLeft } from "lucide-react";

import {
  Badge,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui";

export interface PlaceholderPageProps {
  title: string;
  description: string;
  stageLabel: string;
  emptyStateTitle: string;
  emptyStateDescription: string;
  icon: LucideIcon;
}

export function PlaceholderPage({
  title,
  description,
  stageLabel,
  emptyStateTitle,
  emptyStateDescription,
  icon: Icon,
}: PlaceholderPageProps) {
  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <Badge variant="neutral">{stageLabel}</Badge>
          <Badge variant="warning">Not Connected</Badge>
        </div>
        <h1 className="text-2xl font-semibold tracking-tight text-foreground sm:text-3xl">
          {title}
        </h1>
        <p className="max-w-2xl text-sm leading-relaxed text-secondary">
          {description}
        </p>
      </div>

      <Card>
        <CardHeader className="items-start">
          <span className="flex h-10 w-10 items-center justify-center rounded-xl border border-border bg-elevated text-muted">
            <Icon className="h-5 w-5" aria-hidden="true" />
          </span>
          <CardTitle className="pt-2">{emptyStateTitle}</CardTitle>
          <CardDescription className="max-w-xl">
            {emptyStateDescription}
          </CardDescription>
        </CardHeader>
        <CardContent>
          <Link
            href="/"
            className="inline-flex h-9 items-center justify-center gap-2 rounded-lg border border-border bg-elevated px-3.5 text-sm font-medium text-foreground transition-colors hover:border-border-strong hover:bg-surface-muted"
          >
            <ArrowLeft className="h-4 w-4" aria-hidden="true" />
            Back to Overview
          </Link>
        </CardContent>
      </Card>
    </div>
  );
}
