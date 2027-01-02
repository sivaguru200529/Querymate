import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

export interface TooltipProps {
  content: string;
  enabled?: boolean;
  side?: "right" | "bottom";
  children: ReactNode;
}

/**
 * Lightweight dependency-free tooltip revealed on hover and keyboard focus.
 */
export function Tooltip({
  content,
  enabled = true,
  side = "right",
  children,
}: TooltipProps) {
  if (!enabled) {
    return <>{children}</>;
  }

  return (
    <span className="group/tooltip relative inline-flex w-full justify-center">
      {children}
      <span
        role="tooltip"
        className={cn(
          "pointer-events-none invisible absolute z-50 rounded-md border border-border-strong bg-elevated px-2.5 py-1 text-xs font-medium whitespace-nowrap text-foreground opacity-0 shadow-[var(--qm-shadow-md)] transition-opacity duration-150 group-focus-within/tooltip:visible group-focus-within/tooltip:opacity-100 group-hover/tooltip:visible group-hover/tooltip:opacity-100",
          side === "right"
            ? "top-1/2 left-full ml-2.5 -translate-y-1/2"
            : "top-full left-1/2 mt-2 -translate-x-1/2",
        )}
      >
        {content}
      </span>
    </span>
  );
}
