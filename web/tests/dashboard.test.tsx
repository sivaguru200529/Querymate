import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AuthProvider } from "@/components/auth/auth-provider";
import { BackendHealthProvider } from "@/components/backend/backend-health-provider";
import HomePage from "@/app/page";
import QueryHistoryPage from "@/app/history/page";
import QueryWorkspacePage from "@/app/query/page";
import DatabaseSchemaPage from "@/app/schema/page";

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

const EMPTY_SCHEMA = {
  success: true,
  data: {
    database_name: "postgres",
    schema_name: "public",
    dialect: "postgresql",
    table_count: 0,
    tables: [],
    relationships: [],
    introspected_at: "2026-12-30T08:00:00Z",
  },
};

describe("Dashboard & Placeholder Pages", () => {
  beforeEach(() => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/api/auth/session")) {
          return new Response(JSON.stringify({ authenticated: true }), {
            status: 200,
          });
        }
        if (url.includes("/api/backend/health")) {
          return new Response(JSON.stringify(HEALTH_OK), { status: 200 });
        }
        if (url.includes("/api/backend/schema")) {
          return new Response(JSON.stringify(EMPTY_SCHEMA), { status: 200 });
        }
        if (url.includes("/api/backend/history")) {
          return new Response(
            JSON.stringify({
              success: true,
              data: {
                items: [],
                next_cursor: null,
                has_more: false,
                limit: 20,
              },
            }),
            { status: 200 },
          );
        }
        return new Response("{}", { status: 404 });
      }),
    );
  });

  it("renders welcome header, live health card, capabilities, and disabled query preview", async () => {
    render(
      <AuthProvider>
        <BackendHealthProvider>
          <HomePage />
        </BackendHealthProvider>
      </AuthProvider>,
    );

    expect(
      screen.getByRole("heading", { name: "Welcome to QueryMate" }),
    ).toBeInTheDocument();
    expect(await screen.findByText("Connected")).toBeInTheDocument();
    expect(screen.getByText("Online (postgres)")).toBeInTheDocument();

    expect(
      screen.getByRole("link", { name: /Open Query Workspace/i }),
    ).toHaveAttribute("href", "/query");

    expect(
      screen.getByRole("button", { name: /Generate SQL/i }),
    ).toBeDisabled();
    expect(
      screen.getByLabelText("Natural-language prompt"),
    ).toBeDisabled();
  });

  it("renders schema explorer empty state and placeholder routes without fake data", async () => {
    const { rerender } = render(
      <AuthProvider>
        <BackendHealthProvider>
          <QueryWorkspacePage />
        </BackendHealthProvider>
      </AuthProvider>,
    );
    expect(
      screen.getByRole("heading", { name: "Query Workspace" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /Run Query/i }),
    ).toBeEnabled();

    rerender(
      <AuthProvider>
        <DatabaseSchemaPage />
      </AuthProvider>,
    );
    expect(
      await screen.findByRole("heading", { name: "No tables found" }),
    ).toBeInTheDocument();

    rerender(
      <AuthProvider>
        <QueryHistoryPage />
      </AuthProvider>,
    );
    expect(
      screen.getByRole("heading", { name: "Query History" }),
    ).toBeInTheDocument();
    expect(
      await screen.findByRole("heading", { name: "No queries yet." }),
    ).toBeInTheDocument();
  });
});
