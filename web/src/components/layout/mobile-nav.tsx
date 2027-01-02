"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef } from "react";
import { Database, LogOut, X } from "lucide-react";

import { useAuth } from "@/components/auth/auth-provider";
import { Avatar, Badge, Button } from "@/components/ui";
import { NAV_GROUPS } from "@/lib/navigation";
import { cn } from "@/lib/utils";

export interface MobileNavProps {
  open: boolean;
  onClose: () => void;
}

export function MobileNav({ open, onClose }: MobileNavProps) {
  const pathname = usePathname();
  const router = useRouter();
  const { signOut } = useAuth();
  const closeButtonRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) {
      return;
    }

    closeButtonRef.current?.focus();

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        onClose();
      }
    };

    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    window.addEventListener("keydown", handleKeyDown);

    return () => {
      document.body.style.overflow = previousOverflow;
      window.removeEventListener("keydown", handleKeyDown);
    };
  }, [open, onClose]);

  if (!open) {
    return null;
  }

  return (
    <div
      className="fixed inset-0 z-50 lg:hidden"
      role="dialog"
      aria-modal="true"
      aria-label="Navigation menu"
    >
      <div
        aria-hidden="true"
        className="absolute inset-0 bg-black/65 backdrop-blur-[2px]"
        onClick={onClose}
      />

      <div className="relative flex h-full w-72 max-w-[85vw] flex-col border-r border-border bg-sidebar shadow-[var(--qm-shadow-md)]">
        <div className="flex h-14 shrink-0 items-center justify-between gap-2 border-b border-border px-4">
          <Link
            href="/"
            onClick={onClose}
            className="flex min-w-0 items-center gap-2.5"
          >
            <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-accent-solid text-accent-foreground">
              <Database className="h-4 w-4" aria-hidden="true" />
            </span>
            <span className="truncate text-sm font-semibold tracking-tight text-foreground">
              QueryMate
            </span>
          </Link>

          <button
            ref={closeButtonRef}
            type="button"
            aria-label="Close navigation menu"
            onClick={onClose}
            className="inline-flex h-11 w-11 shrink-0 cursor-pointer items-center justify-center rounded-lg text-secondary transition-colors hover:bg-elevated hover:text-foreground"
          >
            <X className="h-5 w-5" aria-hidden="true" />
          </button>
        </div>

        <nav
          aria-label="Mobile navigation"
          className="flex flex-1 flex-col gap-5 overflow-y-auto px-3 py-4"
        >
          {NAV_GROUPS.map((group) => (
            <div key={group.id} className="flex flex-col gap-1">
              <span className="px-2.5 pb-1 text-[11px] font-semibold tracking-wider text-muted uppercase">
                {group.label}
              </span>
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
                      <Link
                        href={item.href}
                        onClick={onClose}
                        aria-current={isActive ? "page" : undefined}
                        className={cn(
                          "relative flex min-h-11 items-center gap-3 rounded-lg px-3 text-sm font-medium transition-[background-color,color] duration-150",
                          isActive
                            ? "bg-elevated text-foreground"
                            : "text-secondary hover:bg-surface hover:text-foreground",
                        )}
                      >
                        {isActive ? (
                          <span
                            aria-hidden="true"
                            className="absolute top-2 bottom-2 left-0 w-0.5 rounded-full bg-accent"
                          />
                        ) : null}
                        <Icon
                          className={cn(
                            "h-4 w-4 shrink-0",
                            isActive ? "text-accent" : "text-muted",
                          )}
                          aria-hidden="true"
                        />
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
                      </Link>
                    </li>
                  );
                })}
              </ul>
            </div>
          ))}
        </nav>

        <div className="shrink-0 border-t border-border p-3">
          <div className="flex flex-col gap-2.5">
            <div className="flex items-center gap-2.5 rounded-lg px-1.5">
              <Avatar label="Authenticated demo session" initials="DS" size="sm" />
              <div className="flex min-w-0 flex-col">
                <span className="truncate text-xs font-medium text-foreground">
                  Demo Session
                </span>
                <span className="truncate text-[11px] text-muted">
                  Signed in
                </span>
              </div>
            </div>
            <Button
              variant="outline"
              className="min-h-11 w-full justify-start"
              onClick={async () => {
                onClose();
                const ok = await signOut();
                if (ok) {
                  router.replace("/login");
                  router.refresh();
                }
              }}
            >
              <LogOut className="h-4 w-4" aria-hidden="true" />
              Sign out
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}
