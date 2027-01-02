import type { InputHTMLAttributes } from "react";

import { cn } from "@/lib/utils";

export interface InputProps extends InputHTMLAttributes<HTMLInputElement> {
  hasError?: boolean;
}

export function Input({
  className,
  type = "text",
  hasError = false,
  ...props
}: InputProps) {
  return (
    <input
      type={type}
      aria-invalid={hasError || undefined}
      className={cn(
        "h-10 w-full min-w-0 rounded-lg border bg-elevated px-3 text-sm text-foreground placeholder:text-muted transition-[border-color,background-color] duration-150 disabled:cursor-not-allowed disabled:bg-surface-muted disabled:opacity-60",
        hasError ? "border-error" : "border-border hover:border-border-strong",
        className,
      )}
      {...props}
    />
  );
}
