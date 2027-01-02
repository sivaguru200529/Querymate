"use client";

import { usePathname } from "next/navigation";
import { Menu, Moon, Sun } from "lucide-react";

import { AuthStatusControl } from "@/components/auth/auth-status-control";
import {
  useBackendHealth,
  type HealthDisplayStatus,
} from "@/components/backend/backend-health-provider";
import { useTheme } from "@/components/layout/theme-provider";
import {
  Avatar,
  Badge,
  IconButton,
  Separator,
  type BadgeVariant,
} from "@/components/ui";
import { getNavItemByPathname } from "@/lib/navigation";

const HEALTH_BADGE_MAP: Record<
  HealthDisplayStatus,
  { readonly label: string; readonly variant: BadgeVariant }
> = {
  idle: { label: "Checking status...", variant: "neutral" },
  loading: { label: "Checking status...", variant: "neutral" },
  connected: { label: "Connected", variant: "success" },
  degraded: { label: "AI incomplete", variant: "warning" },
  database_unavailable: { label: "Database unavailable", variant: "error" },
  backend_unavailable: { label: "Backend unavailable", variant: "error" },
  timeout: { label: "Connection timed out", variant: "warning" },
  unavailable: { label: "Status unavailable", variant: "warning" },
};

export interface HeaderProps {
  onOpenMobileNav: () => void;
}

export function Header({ onOpenMobileNav }: HeaderProps) {
  const pathname = usePathname();
  const activeItem = getNavItemByPathname(pathname);
  const { theme, toggleTheme } = useTheme();
  const { displayStatus } = useBackendHealth();
  const badge = HEALTH_BADGE_MAP[displayStatus];
  const nextThemeLabel =
    theme === "dark" ? "Switch to light theme" : "Switch to dark theme";

  return (
    <header className="sticky top-0 z-20 flex h-14 shrink-0 items-center justify-between gap-2 border-b border-border bg-background/90 px-3 backdrop-blur sm:gap-3 sm:px-6">
      <div className="flex min-w-0 items-center gap-2">
        <IconButton
          aria-label="Open navigation menu"
          onClick={onOpenMobileNav}
          className="h-11 w-11 lg:hidden"
        >
          <Menu className="h-5 w-5" aria-hidden="true" />
        </IconButton>

        <div className="flex min-w-0 items-center gap-2">
          <span className="hidden text-xs font-medium text-muted sm:inline">
            QueryMate
          </span>
          <span className="hidden text-xs text-muted sm:inline" aria-hidden="true">
            /
          </span>
          <span className="truncate text-sm font-semibold tracking-tight text-foreground">
            {activeItem.label}
          </span>
        </div>
      </div>

      <div className="flex shrink-0 items-center gap-1.5 sm:gap-2">
        <Badge variant={badge.variant} className="hidden md:inline-flex">
          {badge.label}
        </Badge>

        <AuthStatusControl />

        <Separator orientation="vertical" className="hidden h-5 sm:block" />

        <IconButton
          aria-label={nextThemeLabel}
          onClick={toggleTheme}
          title={nextThemeLabel}
          className="h-11 w-11 sm:h-9 sm:w-9"
        >
          {theme === "dark" ? (
            <Sun className="h-4 w-4" aria-hidden="true" />
          ) : (
            <Moon className="h-4 w-4" aria-hidden="true" />
          )}
        </IconButton>

        <Avatar
          label="Authenticated demo session"
          initials="DS"
          size="sm"
          className="hidden sm:inline-flex"
        />
      </div>
    </header>
  );
}
