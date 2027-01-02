"use client";

import { usePathname, useRouter } from "next/navigation";
import {
  useCallback,
  useEffect,
  useState,
  useSyncExternalStore,
  type ReactNode,
} from "react";
import { Moon, Sun } from "lucide-react";

import { useAuth } from "@/components/auth/auth-provider";
import { BackendHealthProvider } from "@/components/backend/backend-health-provider";
import { Header } from "@/components/layout/header";
import { MobileNav } from "@/components/layout/mobile-nav";
import { Sidebar } from "@/components/layout/sidebar";
import { useTheme } from "@/components/layout/theme-provider";
import { IconButton, Spinner } from "@/components/ui";
import { buildLoginRedirectUrl } from "@/lib/auth/redirects";
import { SIDEBAR_STORAGE_KEY } from "@/lib/theme";

const sidebarListeners = new Set<() => void>();

function subscribeSidebar(callback: () => void): () => void {
  sidebarListeners.add(callback);
  return () => {
    sidebarListeners.delete(callback);
  };
}

function readSidebarCollapsed(): boolean {
  try {
    return window.localStorage.getItem(SIDEBAR_STORAGE_KEY) === "true";
  } catch {
    return false;
  }
}

function getServerSidebarSnapshot(): boolean {
  return false;
}

export interface AppShellProps {
  children: ReactNode;
}

export function AppShell({ children }: AppShellProps) {
  const pathname = usePathname();
  const router = useRouter();
  const { status: authStatus } = useAuth();
  const { theme, toggleTheme } = useTheme();
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const collapsed = useSyncExternalStore(
    subscribeSidebar,
    readSidebarCollapsed,
    getServerSidebarSnapshot,
  );

  const isLoginRoute = pathname === "/login";

  useEffect(() => {
    if (!isLoginRoute && authStatus === "unauthenticated") {
      router.replace(buildLoginRedirectUrl(pathname));
    }
  }, [isLoginRoute, authStatus, pathname, router]);

  const handleToggleCollapse = useCallback(() => {
    const next = !readSidebarCollapsed();
    try {
      window.localStorage.setItem(SIDEBAR_STORAGE_KEY, String(next));
    } catch {
      // Ignore restricted storage errors.
    }
    sidebarListeners.forEach((listener) => listener());
  }, []);

  const handleOpenMobileNav = useCallback(() => {
    setMobileNavOpen(true);
  }, []);

  const handleCloseMobileNav = useCallback(() => {
    setMobileNavOpen(false);
  }, []);

  if (isLoginRoute) {
    const nextThemeLabel =
      theme === "dark" ? "Switch to light theme" : "Switch to dark theme";
    return (
      <div className="relative flex min-h-screen w-full flex-col overflow-x-hidden bg-background text-foreground">
        <div className="flex h-14 w-full items-center justify-end px-4 sm:px-6">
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
        </div>
        <main
          id="main-content"
          className="flex flex-1 items-center justify-center px-4 py-8 sm:px-6"
        >
          {children}
        </main>
        <footer className="px-4 py-4 text-center text-xs text-muted sm:px-6">
          QueryMate · Read-only Natural Language to SQL
        </footer>
      </div>
    );
  }

  // Prevent protected navigation or page content from flashing before auth resolves.
  if (authStatus !== "authenticated") {
    return (
      <div
        role="status"
        aria-live="polite"
        className="flex min-h-screen w-full flex-col items-center justify-center gap-3 bg-background px-4 text-foreground"
      >
        <Spinner
          size="lg"
          label={
            authStatus === "loading"
              ? "Checking session"
              : "Redirecting to sign in"
          }
        />
        <p className="text-sm text-secondary">
          {authStatus === "loading"
            ? "Checking session..."
            : "Redirecting to sign in..."}
        </p>
      </div>
    );
  }

  return (
    <BackendHealthProvider>
      <div className="flex min-h-screen w-full overflow-x-hidden bg-background text-foreground">
        <a
          href="#main-content"
          className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-[60] focus:rounded-lg focus:bg-accent-solid focus:px-3 focus:py-2 focus:text-sm focus:font-medium focus:text-accent-foreground"
        >
          Skip to main content
        </a>

        <Sidebar
          collapsed={collapsed}
          onToggleCollapse={handleToggleCollapse}
        />
        <MobileNav open={mobileNavOpen} onClose={handleCloseMobileNav} />

        <div className="flex min-w-0 flex-1 flex-col">
          <Header onOpenMobileNav={handleOpenMobileNav} />

          <main
            id="main-content"
            tabIndex={-1}
            className="mx-auto flex w-full max-w-6xl flex-1 flex-col gap-8 px-4 py-6 outline-none sm:px-6 sm:py-8 lg:px-8"
          >
            {children}
          </main>

          <footer className="border-t border-border px-4 py-4 sm:px-6 lg:px-8">
            <div className="mx-auto flex w-full max-w-6xl flex-col gap-1 text-xs text-muted sm:flex-row sm:items-center sm:justify-between">
              <span>QueryMate · Read-only Natural Language to SQL</span>
              <span>Authenticated BFF Workspace · Stage 3.3</span>
            </div>
          </footer>
        </div>
      </div>
    </BackendHealthProvider>
  );
}
