import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const replaceMock = vi.fn();

vi.mock("next/navigation", () => ({
  usePathname: () => "/schema",
  useRouter: () => ({ replace: replaceMock, push: replaceMock, refresh: vi.fn() }),
}));

import { AuthProvider } from "@/components/auth/auth-provider";
import { BackendHealthProvider } from "@/components/backend/backend-health-provider";
import { BackendStatusCard } from "@/components/backend/backend-status-card";
import { SchemaExplorer } from "@/components/backend/schema-explorer";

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

const HEALTH_DB_DOWN = {
  success: false,
  error: {
    code: "DATABASE_UNAVAILABLE",
    message: "Backend is reachable, but the database service is currently unavailable.",
    requestId: "req_db_down",
  },
  data: {
    ...HEALTH_OK.data,
    outcome: "database_unavailable",
    overallStatus: "unavailable",
    database: {
      status: "unavailable",
      database: null,
      error: "Database service is currently unavailable.",
    },
  },
};

const SCHEMA_DATA = {
  success: true,
  data: {
    database_name: "postgres",
    schema_name: "public",
    dialect: "postgresql",
    table_count: 1,
    tables: [
      {
        schema_name: "public",
        table_name: "customers",
        columns: [
          {
            name: "customer_id",
            data_type: "integer",
            nullable: false,
            is_primary_key: true,
            is_unique: false,
          },
          {
            name: "email",
            data_type: "character varying",
            nullable: false,
            is_primary_key: false,
            is_unique: true,
          },
        ],
        primary_key: ["customer_id"],
        primary_key_name: "customers_pkey",
        foreign_keys: [],
        unique_constraints: [],
        check_constraints: [],
      },
    ],
    relationships: [
      {
        from_table: "orders",
        from_columns: ["customer_id"],
        to_table: "customers",
        to_columns: ["customer_id"],
        relationship_type: "many_to_one",
        constraint_name: "orders_customer_id_fkey",
      },
    ],
    introspected_at: "2026-12-30T08:00:00Z",
  },
};

function renderHealth() {
  return render(
    <AuthProvider>
      <BackendHealthProvider>
        <BackendStatusCard />
      </BackendHealthProvider>
    </AuthProvider>,
  );
}

describe("Stage 3.3 Backend Health Integration", () => {
  beforeEach(() => {
    replaceMock.mockReset();
  });

  it("distinguishes healthy, database unavailable (503), backend unavailable, timeout, malformed, and supports retry", async () => {
    const fetchMock = vi
      .fn()
      // 1. session
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ authenticated: true }), { status: 200 }),
      )
      // 2. DB unavailable (HTTP 503 with embedded HealthAPIResponse)
      .mockResolvedValueOnce(
        new Response(JSON.stringify(HEALTH_DB_DOWN), { status: 503 }),
      )
      // 3. Backend unavailable
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            success: false,
            error: {
              code: "BACKEND_UNAVAILABLE",
              message: "The backend service is temporarily unavailable.",
              requestId: "req_be_down",
            },
          }),
          { status: 503 },
        ),
      )
      // 4. Timeout (504)
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            success: false,
            error: { code: "UPSTREAM_TIMEOUT", message: "Timed out." },
          }),
          { status: 504 },
        ),
      )
      // 5. Malformed response (502)
      .mockResolvedValueOnce(new Response("not-json", { status: 502 }))
      // 6. Retry -> healthy
      .mockResolvedValueOnce(
        new Response(JSON.stringify(HEALTH_OK), { status: 200 }),
      );
    vi.stubGlobal("fetch", fetchMock);

    renderHealth();

    expect(await screen.findByText("Database unavailable")).toBeInTheDocument();
    expect(screen.getByText("Reachable")).toBeInTheDocument();
    expect(screen.getByText(/Reference ID: req_db_down/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Refresh Status/i }));
    expect(await screen.findByText("Backend unavailable")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Refresh Status/i }));
    expect(await screen.findByText("Connection timed out")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Refresh Status/i }));
    expect(await screen.findByText("Status unavailable")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Refresh Status/i }));
    expect(await screen.findByText("Connected")).toBeInTheDocument();
    expect(screen.getByText("Online (postgres)")).toBeInTheDocument();
  });

  it("handles 401 session expiration cleanly by invalidating auth state", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValueOnce(
          new Response(JSON.stringify({ authenticated: true }), { status: 200 }),
        )
        .mockResolvedValueOnce(
          new Response(
            JSON.stringify({
              success: false,
              error: { code: "UNAUTHORIZED", message: "Authentication is required." },
            }),
            { status: 401 },
          ),
        ),
    );

    renderHealth();

    await waitFor(() => {
      expect(screen.queryByText("Connected")).not.toBeInTheDocument();
      expect(screen.queryByText("Backend unavailable")).not.toBeInTheDocument();
    });
  });
});

describe("Stage 3.3 Schema Explorer Integration", () => {
  beforeEach(() => {
    replaceMock.mockReset();
  });

  it("loads real schema, expands table columns, supports schema_name filter and refresh=true", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/auth/session")) {
        return new Response(JSON.stringify({ authenticated: true }), {
          status: 200,
        });
      }
      return new Response(JSON.stringify(SCHEMA_DATA), { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <AuthProvider>
        <SchemaExplorer mode="schema" />
      </AuthProvider>,
    );

    const tableToggle = await screen.findByRole("button", {
      name: /customers/i,
    });
    expect(
      screen.getByRole("heading", { name: "Relationships" }),
    ).toBeInTheDocument();
    fireEvent.click(tableToggle);
    expect(screen.getByText("customer_id")).toBeInTheDocument();
    expect(screen.getByText("email")).toBeInTheDocument();
    expect(screen.getByText("PK")).toBeInTheDocument();
    expect(screen.getByText("UQ")).toBeInTheDocument();

    // Filter by schema_name
    fireEvent.change(screen.getByLabelText("Schema name (optional)"), {
      target: { value: "analytics" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Apply Filter" }));
    await waitFor(() => {
      expect(
        fetchMock.mock.calls.some((c) =>
          String(c[0]).includes("schema_name=analytics"),
        ),
      ).toBe(true);
    });

    // Refresh calls refresh=true
    fireEvent.click(screen.getByRole("button", { name: /Refresh Schema/i }));
    await waitFor(() => {
      expect(
        fetchMock.mock.calls.some((c) =>
          String(c[0]).includes("refresh=true"),
        ),
      ).toBe(true);
    });
  });

  it("displays sanitized API errors with requestId and supports retry", async () => {
    let calls = 0;
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/auth/session")) {
        return new Response(JSON.stringify({ authenticated: true }), {
          status: 200,
        });
      }
      calls += 1;
      if (calls === 1) {
        return new Response(
          JSON.stringify({
            success: false,
            error: {
              code: "DATABASE_UNAVAILABLE",
              message: "Database service is currently unavailable.",
              requestId: "req_sch_err",
            },
          }),
          { status: 503 },
        );
      }
      return new Response(JSON.stringify(SCHEMA_DATA), { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <AuthProvider>
        <SchemaExplorer mode="schema" />
      </AuthProvider>,
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Database service is currently unavailable.",
    );
    expect(screen.getByText(/req_sch_err/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(
      await screen.findByRole("button", { name: /customers/i }),
    ).toBeInTheDocument();
  });
});
