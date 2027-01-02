import { User } from "lucide-react";

import { cn } from "@/lib/utils";

export type AvatarSize = "sm" | "md";

export interface AvatarProps {
  label: string;
  initials?: string;
  size?: AvatarSize;
  className?: string;
}

const sizeClasses: Record<AvatarSize, string> = {
  sm: "h-7 w-7 text-[11px]",
  md: "h-8 w-8 text-xs",
};

export function Avatar({
  label,
  initials,
  size = "md",
  className,
}: AvatarProps) {
  return (
    <span
      role="img"
      aria-label={label}
      className={cn(
        "inline-flex shrink-0 items-center justify-center rounded-full border border-border-strong bg-elevated font-medium text-secondary",
        sizeClasses[size],
        className,
      )}
    >
      {initials ? (
        <span aria-hidden="true">{initials}</span>
      ) : (
        <User className="h-3.5 w-3.5" aria-hidden="true" />
      )}
    </span>
  );
}
