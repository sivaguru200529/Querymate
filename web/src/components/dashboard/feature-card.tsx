import type { LucideIcon } from "lucide-react";

import {
  Badge,
  Card,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui";

export interface FeatureCardProps {
  title: string;
  description: string;
  icon: LucideIcon;
  statusLabel: string;
}

export function FeatureCard({
  title,
  description,
  icon: Icon,
  statusLabel,
}: FeatureCardProps) {
  return (
    <Card interactive className="flex h-full flex-col justify-between">
      <CardHeader className="gap-3">
        <div className="flex items-start justify-between gap-2">
          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-border bg-elevated text-accent">
            <Icon className="h-4 w-4" aria-hidden="true" />
          </span>
          <Badge variant="neutral">{statusLabel}</Badge>
        </div>
        <div className="flex flex-col gap-1.5">
          <CardTitle>{title}</CardTitle>
          <CardDescription>{description}</CardDescription>
        </div>
      </CardHeader>
    </Card>
  );
}
