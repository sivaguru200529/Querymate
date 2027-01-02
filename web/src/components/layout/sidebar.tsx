"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  Database,
  LogOut,
  PanelLeftClose,
  PanelLeftOpen,
} from "lucide-react";

import { useAuth } from "@/components/auth/auth-provider";
import {
  Avatar,
  Badge,
  IconButton,
  Separator,
  Tooltip,
} from "@/components/ui";
import { NAV_GROUPS } from "@/lib/navigation";
import { cn } from "@/lib/utils";

export interface SidebarProps {
  collapsed: boolean;
  onToggleCollapse: () => void;
}

function formatExpiryLabel(expiresAt: string | null): string {
  if (!expiresAt) {
    return "Signed in";
  }
  const date = new Date(expiresAt);
  if (Number.isNaN(date.getTime())) {
    return "Signed in";
  }
  return `Active until ${date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}`;
}

export function Sidebar({ collapsed, onToggleCollapse }: SidebarProps) {
  const pathname = usePathname();
  const router = useRouter();
  const { expiresAt, signOut } = useAuth();

  return (
    <aside
      aria-label="Workspace sidebar"
      className={cn(
        "sticky top-0 hidden h-screen shrink-0 flex-col border-r border-border bg-sidebar transition-[width] duration-200 ease-[var(--qm-ease)] lg:flex",
        collapsed ? "w-[68px]" : "w-64",
      )}
    >
      {/* Workspace identity header */}
      <div
        className={cn(
          "flex h-14 shrink-0 items-center border-b border-border px-3",
          collapsed ? "justify-center" : "justify-between gap-2",
        )}
      >
        <Link
          href="/"
          className={cn(
            "flex min-w-0 items-center gap-2.5 rounded-lg py-1 transition-opacity hover:opacity-90",
            collapsed && "justify-center",
          )}
          aria-label="QueryMate home"
        >
          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-accent-solid text-accent-foreground shadow-[var(--qm-shadow-sm)]">
            <Database className="h-4 w-4" aria-hidden="true" />
          </span>
          {!collapsed ? (
            <span className="flex min-w-0 flex-col">
              <span className="truncate text-sm font-semibold tracking-tight text-foreground">
                QueryMate
              </span>
              <span className="truncate text-[11px] text-muted">
                PostgreSQL · Read-Only
              </span>
            </span>
          ) : null}
        </Link>

        {!collapsed ? (
          <IconButton
            aria-label="Collapse sidebar"
            aria-expanded={!collapsed}
            onClick={onToggleCollapse}
            size="sm"
          >
            <PanelLeftClose className="h-4 w-4" aria-hidden="true" />
          </IconButton>
        ) : null}
      </div>

      {collapsed ? (
        <div className="flex justify-center pt-2.5">
          <Tooltip content="Expand sidebar" side="right">
            <IconButton
              aria-label="Expand sidebar"
              aria-expanded={!collapsed}
              onClick={onToggleCollapse}
              size="sm"
            >
              <PanelLeftOpen className="h-4 w-4" aria-hidden="true" />
            </IconButton>
          </Tooltip>
        </div>
      ) : null}

      {/* Grouped navigation */}
      <nav
        aria-label="Primary navigation"
        className="flex flex-1 flex-col gap-5 overflow-y-auto px-2.5 py-4"
      >
        {NAV_GROUPS.map((group) => (
          <div key={group.id} className="flex flex-col gap-1">
            {!collapsed ? (
              <span className="px-2.5 pb-1 text-[11px] font-semibold tracking-wider text-muted uppercase">
                {group.label}
              </span>
            ) : (
              <Separator className="mx-auto mb-1 w-6" />
            )}

            <ul className="flex flex-col gap-0.5">
              {group.items.map((item) => {
                const Icon = item.icon;
                const isActive =
                  item.href === "/"
                    ? pathname === "/"
                    : pathname === item.href ||
                      pathname.startsWith(`${item.href}/`);

                return (
                  <li key={item.id}>
                    <Tooltip
                      content={item.label}
                      enabled={collapsed}
                      side="right"
                    >
                      <Link
                        href={item.href}
                        aria-current={isActive ? "page" : undefined}
                        aria-label={collapsed ? item.label : undefined}
                        className={cn(
                          "relative flex min-h-9 w-full items-center rounded-lg text-sm font-medium transition-[background-color,color] duration-150",
                          collapsed
                            ? "justify-center px-2"
                            : "gap-2.5 px-2.5",
                          isActive
                            ? "bg-elevated text-foreground"
                            : "text-secondary hover:bg-surface hover:text-foreground",
                        )}
                      >
                        {isActive ? (
                          <span
                            aria-hidden="true"
                            className="absolute top-1.5 bottom-1.5 left-0 w-0.5 rounded-full bg-accent"
                          />
                        ) : null}
                        <Icon
                          className={cn(
                            "h-4 w-4 shrink-0",
                            isActive ? "text-accent" : "text-muted",
                          )}
                          aria-hidden="true"
                        />
                        {!collapsed ? (
                          <>
                            <span className="min-w-0 flex-1 truncate">
                              {item.label}
                            </span>
                            {item.badge ? (
                              <Badge
                                variant="neutral"
                                className="px-1.5 py-0 text-[10px]"
                              >
                                {item.badge}
                              </Badge>
                            ) : null}
                          </>
                        ) : null}
                      </Link>
                    </Tooltip>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
      </nav>

      {/* Honest authenticated session slot */}
      <div className="shrink-0 border-t border-border p-2.5">
        <Tooltip content="Demo Session" enabled={collapsed} side="right">
          <div
            className={cn(
              "flex items-center rounded-lg p-1.5",
              collapsed ? "justify-center" : "gap-2.5",
            )}
          >
            <Avatar label="Authenticated demo session" initials="DS" size="sm" />
            {!collapsed ? (
              <>
                <div className="flex min-w-0 flex-1 flex-col">
                  <span className="truncate text-xs font-medium text-foreground">
                    Demo Session
                  </span>
                  <span className="truncate text-[11px] text-muted">
                    {formatExpiryLabel(expiresAt)}
                  </span>
                </div>
                <IconButton
                  aria-label="Sign out"
                  size="sm"
                  onClick={async () => {
                    const ok = await signOut();
                    if (ok) {
                      router.replace("/login");
                      router.refresh();
                    }
                  }}
                >
                  <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
                </IconButton>
              </>
            ) : null}
          </div>
        </Tooltip>
      </div>
    </aside>
  );
}
