import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

let mockPathname = "/";
const replaceMock = vi.fn();
const pushMock = vi.fn();
const refreshMock = vi.fn();

vi.mock("next/navigation", () => ({
  usePathname: () => mockPathname,
  useRouter: () => ({
    replace: replaceMock,
    push: pushMock,
    refresh: refreshMock,
  }),
}));

import { AuthProvider } from "@/components/auth/auth-provider";
import { AppShell } from "@/components/layout/app-shell";
import { ThemeProvider } from "@/components/layout/theme-provider";
import { ThemeSettingsCard } from "@/components/dashboard/theme-settings-card";
import { SIDEBAR_STORAGE_KEY, THEME_STORAGE_KEY } from "@/lib/theme";

const HEALTH_OK = {
  success: true,
  data: {
    outcome: "healthy",
    backendReachable: true,
    overallStatus: "ok",
    database: { status: "ok", database: "postgres", error: null },
    llm: {
      model: "gemini-3.5-flash-lite",
      apiKeyConfigured: true,
      timeoutSeconds: 30,
      maxOutputTokens: 2048,
      maxAttempts: 3,
      temperature: 0,
    },
    timestamp: "2026-12-30T08:00:00Z",
  },
};

function makeAuthenticatedFetchMock() {
  return vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url.includes("/api/auth/session")) {
      return new Response(
        JSON.stringify({
          authenticated: true,
          expiresAt: "2026-12-30T20:00:00.000Z",
        }),
        { status: 200 },
      );
    }
    if (url.includes("/api/backend/health")) {
      return new Response(JSON.stringify(HEALTH_OK), { status: 200 });
    }
    if (url.includes("/api/auth/logout")) {
      return new Response(JSON.stringify({ authenticated: false }), {
        status: 200,
      });
    }
    return new Response("{}", { status: 404 });
  });
}

function renderShell(content = <div>Workspace content</div>) {
  return render(
    <ThemeProvider>
      <AuthProvider>
        <AppShell>{content}</AppShell>
      </AuthProvider>
    </ThemeProvider>,
  );
}

describe("AppShell, Auth Gate, Navigation & Theme", () => {
  beforeEach(() => {
    mockPathname = "/";
    replaceMock.mockReset();
    pushMock.mockReset();
    refreshMock.mockReset();
    window.localStorage.clear();
    document.documentElement.setAttribute("data-theme", "dark");
    vi.stubGlobal("fetch", makeAuthenticatedFetchMock());
  });

  it("hides protected content while checking session and redirects unauthenticated users to /login?next=", async () => {
    mockPathname = "/schema";
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ authenticated: false }), { status: 200 }),
      ),
    );
    renderShell(<div>SECRET PROTECTED SCHEMA</div>);

    expect(screen.queryByText("SECRET PROTECTED SCHEMA")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Workspace sidebar")).not.toBeInTheDocument();

    await waitFor(() => {
      expect(replaceMock).toHaveBeenCalledWith("/login?next=%2Fschema");
    });
    expect(screen.queryByText("SECRET PROTECTED SCHEMA")).not.toBeInTheDocument();
  });

  it("renders grouped sidebar navigation items and marks the active route when authenticated", async () => {
    mockPathname = "/schema";
    renderShell();

    const sidebar = await screen.findByLabelText("Workspace sidebar");
    expect(sidebar).toHaveClass("hidden", "lg:flex");

    const nav = within(sidebar).getByRole("navigation", {
      name: "Primary navigation",
    });

    for (const group of ["Workspace", "Data", "Account"]) {
      expect(within(nav).getByText(group)).toBeInTheDocument();
    }

    for (const label of [
      "Overview",
      "Query Workspace",
      "Query History",
      "Saved Queries",
      "Database Schema",
      "Tables",
      "Settings",
    ]) {
      expect(
        within(nav).getByRole("link", { name: new RegExp(label) }),
      ).toBeInTheDocument();
    }

    expect(
      within(nav).getByRole("link", { name: /Database Schema/i }),
    ).toHaveAttribute("aria-current", "page");
    expect(
      within(nav).getByRole("link", { name: /Overview/i }),
    ).not.toHaveAttribute("aria-current");
    expect(within(sidebar).getByText("Demo Session")).toBeInTheDocument();
  });

  it("collapses and expands the desktop sidebar, exposing tooltips and persisting preference", async () => {
    renderShell();

    const sidebar = await screen.findByLabelText("Workspace sidebar");
    const collapseBtn = screen.getByRole("button", {
      name: "Collapse sidebar",
    });
    expect(collapseBtn).toHaveAttribute("aria-expanded", "true");
    expect(sidebar).toHaveClass("w-64");

    fireEvent.click(collapseBtn);

    expect(sidebar).toHaveClass("w-[68px]");
    expect(window.localStorage.getItem(SIDEBAR_STORAGE_KEY)).toBe("true");
    const expandBtn = screen.getByRole("button", { name: "Expand sidebar" });
    expect(expandBtn).toHaveAttribute("aria-expanded", "false");

    const tooltips = within(sidebar).getAllByRole("tooltip");
    expect(tooltips.some((el) => el.textContent === "Query Workspace")).toBe(
      true,
    );

    fireEvent.click(expandBtn);
    expect(sidebar).toHaveClass("w-64");
    expect(window.localStorage.getItem(SIDEBAR_STORAGE_KEY)).toBe("false");
  });

  it("opens and closes the mobile drawer via button, Escape, link click, and Sign out", async () => {
    renderShell();

    const openBtn = await screen.findByRole("button", {
      name: "Open navigation menu",
    });
    expect(openBtn).toHaveClass("lg:hidden");

    // Open and close via Close button
    fireEvent.click(openBtn);
    const dialog = screen.getByRole("dialog", { name: "Navigation menu" });
    const closeBtn = within(dialog).getByRole("button", {
      name: "Close navigation menu",
    });
    expect(closeBtn).toHaveFocus();
    fireEvent.click(closeBtn);
    expect(
      screen.queryByRole("dialog", { name: "Navigation menu" }),
    ).not.toBeInTheDocument();

    // Escape closes
    fireEvent.click(openBtn);
    fireEvent.keyDown(window, { key: "Escape" });
    expect(
      screen.queryByRole("dialog", { name: "Navigation menu" }),
    ).not.toBeInTheDocument();

    // Link click closes
    fireEvent.click(openBtn);
    const mobileNav = within(
      screen.getByRole("dialog", { name: "Navigation menu" }),
    ).getByRole("navigation", { name: "Mobile navigation" });
    fireEvent.click(within(mobileNav).getByRole("link", { name: /Tables/i }));
    expect(
      screen.queryByRole("dialog", { name: "Navigation menu" }),
    ).not.toBeInTheDocument();

    // Sign out closes drawer and redirects to /login
    fireEvent.click(openBtn);
    const drawerSignOut = within(
      screen.getByRole("dialog", { name: "Navigation menu" }),
    ).getByRole("button", { name: /Sign out/i });
    fireEvent.click(drawerSignOut);

    await waitFor(() => {
      expect(replaceMock).toHaveBeenCalledWith("/login");
    });
    expect(
      screen.queryByRole("dialog", { name: "Navigation menu" }),
    ).not.toBeInTheDocument();
  });

  it("toggles dark/light theme and persists preference in localStorage", async () => {
    renderShell(<ThemeSettingsCard />);

    await screen.findByRole("heading", { name: "Appearance" });
    expect(document.documentElement.getAttribute("data-theme")).toBe("dark");
    fireEvent.click(
      screen.getByRole("button", { name: "Switch to light theme" }),
    );

    expect(document.documentElement.getAttribute("data-theme")).toBe("light");
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe("light");
    expect(screen.getByRole("button", { name: "Light" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );

    fireEvent.click(screen.getByRole("button", { name: "Dark" }));
    expect(document.documentElement.getAttribute("data-theme")).toBe("dark");
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe("dark");
  });

  it("restores persisted light theme and includes skip link", async () => {
    window.localStorage.setItem(THEME_STORAGE_KEY, "light");
    renderShell();

    const skipLink = await screen.findByRole("link", {
      name: "Skip to main content",
    });
    expect(document.documentElement.getAttribute("data-theme")).toBe("light");
    expect(skipLink).toHaveAttribute("href", "#main-content");
    expect(screen.getByRole("main")).toHaveAttribute("id", "main-content");
  });
});
