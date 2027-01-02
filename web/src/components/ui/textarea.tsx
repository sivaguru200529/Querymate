import type { ComponentProps } from "react";

import { cn } from "@/lib/utils";

export interface TextareaProps extends ComponentProps<"textarea"> {
  hasError?: boolean;
}

export function Textarea({
  className,
  hasError = false,
  rows = 3,
  ...props
}: TextareaProps) {
  return (
    <textarea
      rows={rows}
      aria-invalid={hasError || undefined}
      className={cn(
        "w-full min-w-0 resize-y rounded-lg border bg-elevated px-3 py-2.5 text-sm leading-relaxed text-foreground placeholder:text-muted transition-[border-color,background-color] duration-150 disabled:cursor-not-allowed disabled:bg-surface-muted disabled:opacity-60",
        hasError ? "border-error" : "border-border hover:border-border-strong",
        className,
      )}
      {...props}
    />
  );
}
