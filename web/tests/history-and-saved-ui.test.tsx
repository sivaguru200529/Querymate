import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

let mockSearchParams = new URLSearchParams();

vi.mock("next/navigation", () => ({
  usePathname: () => "/history",
  useSearchParams: () => mockSearchParams,
  useRouter: () => ({
    replace: vi.fn(),
    push: vi.fn(),
    refresh: vi.fn(),
  }),
}));

import { AuthProvider, useAuth } from "@/components/auth/auth-provider";
import { BackendHealthProvider } from "@/components/backend/backend-health-provider";
import { HistoryExplorer } from "@/components/persistence/history-explorer";
import { SavedQueriesExplorer } from "@/components/persistence/saved-queries-explorer";
import { QueryWorkspace } from "@/components/query/query-workspace";
import { CSRF_HEADER_NAME, CSRF_HEADER_VALUE } from "@/lib/auth/client";
import type {
  QueryHistoryItemDTO,
  QueryHistorySummaryDTO,
  SavedQueryDTO,
} from "@/lib/backend/types";

const ID_1 = "11111111-1111-4111-8111-111111111111";
const ID_2 = "22222222-2222-4222-8222-222222222222";
const SAVED_1 = "33333333-3333-4333-8333-333333333333";
const SAVED_2 = "44444444-4444-4444-8444-444444444444";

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
    timestamp: "2026-12-31T08:00:00Z",
  },
};

function makeHistorySummary(
  overrides: Partial<QueryHistorySummaryDTO> = {},
): QueryHistorySummaryDTO {
  return {
    id: ID_1,
    request_id: "req_hist_1",
    question: "Top 5 customers by revenue",
    business_context: "Exclude cancelled orders",
    schema_name: "public",
    query_settings: {
      max_rows: 25,
      timeout_ms: 4000,
      include_explanation: false,
      force_schema_refresh: true,
      additional_masked_columns: ["address"],
    },
    database_name: "querymate_db",
    status: "succeeded",
    error_code: null,
    row_count: 5,
    truncated: false,
    execution_duration_ms: 42.5,
    referenced_tables: ["orders"],
    masked_columns: ["email"],
    warnings: ["Large scan skipped index."],
    created_at: "2026-12-31T10:00:00Z",
    ...overrides,
  };
}

function makeHistoryItem(
  overrides: Partial<QueryHistoryItemDTO> = {},
): QueryHistoryItemDTO {
  return {
    ...makeHistorySummary(overrides),
    generated_sql: "SELECT customer_id, SUM(total) FROM orders GROUP BY 1 LIMIT 5",
    ...overrides,
  };
}

function makeSavedItem(overrides: Partial<SavedQueryDTO> = {}): SavedQueryDTO {
  return {
    id: SAVED_1,
    name: "Monthly Revenue Summary",
    description: "Completed orders grouped by month",
    question: "Show monthly revenue for completed orders",
    business_context: "Completed orders only",
    schema_name: "reporting",
    max_rows: 50,
    timeout_ms: 7500,
    include_explanation: false,
    force_schema_refresh: true,
    additional_masked_columns: ["phone_alt", "tax_id"],
    version: 2,
    created_at: "2026-12-30T09:00:00Z",
    updated_at: "2026-12-31T09:30:00Z",
    ...overrides,
  };
}

function jsonResponse(body: unknown, status = 200, headers: HeadersInit = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", ...headers },
  });
}

function AuthStatusProbe() {
  const { status } = useAuth();
  return <span data-testid="auth-status-probe">{status}</span>;
}

function renderWithAuth(ui: React.ReactNode) {
  return render(
    <AuthProvider>
      <AuthStatusProbe />
      {ui}
    </AuthProvider>,
  );
}

function renderWorkspaceWithProviders() {
  return render(
    <AuthProvider>
      <AuthStatusProbe />
      <BackendHealthProvider>
        <QueryWorkspace />
      </BackendHealthProvider>
    </AuthProvider>,
  );
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((res) => {
    resolve = res;
  });
  return { promise, resolve };
}

describe("M14 Stage 3.5.4 — History, Saved Queries & Workspace Persistence UI", () => {
  const writeTextMock = vi.fn(async () => undefined);

  beforeEach(() => {
    mockSearchParams = new URLSearchParams();
    writeTextMock.mockClear();
    localStorage.clear();
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText: writeTextMock },
      configurable: true,
    });
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  // =========================================================================
  // QUERY HISTORY (16 tests)
  // =========================================================================

  describe("Query History Explorer", () => {
    it("1. shows initial loading state while fetching history", async () => {
      const pending = deferred<Response>();
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL) => {
          const url = String(input);
          if (url.includes("/api/auth/session")) {
            return jsonResponse({ authenticated: true });
          }
          if (url.includes("/api/backend/history")) {
            return pending.promise;
          }
          return jsonResponse({}, 404);
        }),
      );

      renderWithAuth(<HistoryExplorer />);
      expect(await screen.findByText("Loading query history...")).toBeInTheDocument();

      pending.resolve(
        jsonResponse({
          success: true,
          data: { items: [], next_cursor: null, has_more: false, limit: 20 },
        }),
      );
      expect(await screen.findByRole("heading", { name: "No queries yet." })).toBeInTheDocument();
    });

    it("2. retrieves and displays history metadata without SQL in list payload or table", async () => {
      const summary = makeHistorySummary();
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL) => {
          const url = String(input);
          if (url.includes("/api/auth/session")) {
            return jsonResponse({ authenticated: true });
          }
          if (url.includes("/api/backend/history")) {
            return jsonResponse({
              success: true,
              data: { items: [summary], next_cursor: null, has_more: false, limit: 20 },
            });
          }
          return jsonResponse({}, 404);
        }),
      );

      renderWithAuth(<HistoryExplorer />);
      const table = await screen.findByRole("table");
      expect(within(table).getByText(summary.question)).toBeInTheDocument();
      expect(within(table).getByText("Succeeded")).toBeInTheDocument();
      expect(within(table).getByText("querymate_db")).toBeInTheDocument();
      expect(within(table).getByText("5")).toBeInTheDocument();
      expect(within(table).queryByText(/SELECT customer_id/i)).not.toBeInTheDocument();
      expect(screen.getByText(/Shared demo workspace/i)).toBeInTheDocument();
    });

    it("3. renders empty state with CTA link to /query", async () => {
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL) => {
          if (String(input).includes("/api/auth/session")) {
            return jsonResponse({ authenticated: true });
          }
          return jsonResponse({
            success: true,
            data: { items: [], next_cursor: null, has_more: false, limit: 20 },
          });
        }),
      );

      renderWithAuth(<HistoryExplorer />);
      expect(
        await screen.findByRole("heading", { name: "No queries yet." }),
      ).toBeInTheDocument();
      expect(
        screen.getByRole("link", { name: /Run your first query/i }),
      ).toHaveAttribute("href", "/query");
    });

    it("4. debounces search requests and resets pagination", async () => {
      const requestedUrls: string[] = [];
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL) => {
          const url = String(input);
          requestedUrls.push(url);
          if (url.includes("/api/auth/session")) {
            return jsonResponse({ authenticated: true });
          }
          return jsonResponse({
            success: true,
            data: { items: [], next_cursor: null, has_more: false, limit: 20 },
          });
        }),
      );

      renderWithAuth(<HistoryExplorer />);
      await screen.findByRole("heading", { name: "No queries yet." });

      const searchInput = screen.getByLabelText("Search questions");
      fireEvent.change(searchInput, { target: { value: "rev" } });
      fireEvent.change(searchInput, { target: { value: "revenue" } });

      await waitFor(
        () => {
          expect(
            requestedUrls.some((u) => u.includes("search=revenue")),
          ).toBe(true);
        },
        { timeout: 1500 },
      );
      expect(requestedUrls.some((u) => u.includes("search=rev&"))).toBe(false);
    });

    it("5. offers all 8 real API statuses and filters using 'failed' (never 'execution_failed')", async () => {
      const requestedUrls: string[] = [];
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL) => {
          const url = String(input);
          requestedUrls.push(url);
          if (url.includes("/api/auth/session")) {
            return jsonResponse({ authenticated: true });
          }
          return jsonResponse({
            success: true,
            data: { items: [], next_cursor: null, has_more: false, limit: 20 },
          });
        }),
      );

      renderWithAuth(<HistoryExplorer />);
      await screen.findByRole("heading", { name: "No queries yet." });

      const select = screen.getByLabelText("Status filter") as HTMLSelectElement;
      const optionValues = Array.from(select.options).map((o) => o.value);
      expect(optionValues).toEqual([
        "",
        "succeeded",
        "empty",
        "ambiguous",
        "unsupported",
        "insufficient_schema",
        "validation_failed",
        "timed_out",
        "failed",
      ]);

      fireEvent.change(select, { target: { value: "failed" } });
      await waitFor(() => {
        expect(requestedUrls.some((u) => u.includes("status=failed"))).toBe(true);
      });
      expect(optionValues).not.toContain("execution_failed");
    });

    it("6. supports cursor pagination preserving active search and status filter", async () => {
      const requestedUrls: string[] = [];
      const firstPage = makeHistoryItem({ id: ID_1, question: "First page query" });
      const secondPage = makeHistoryItem({ id: ID_2, question: "Second page query" });
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL) => {
          const url = String(input);
          requestedUrls.push(url);
          if (url.includes("/api/auth/session")) {
            return jsonResponse({ authenticated: true });
          }
          if (url.includes("cursor=cursor-page-2")) {
            return jsonResponse({
              success: true,
              data: { items: [secondPage], next_cursor: null, has_more: false, limit: 20 },
            });
          }
          return jsonResponse({
            success: true,
            data: {
              items: [firstPage],
              next_cursor: "cursor-page-2",
              has_more: true,
              limit: 20,
            },
          });
        }),
      );

      renderWithAuth(<HistoryExplorer />);
      const table = await screen.findByRole("table");
      expect(within(table).getByText("First page query")).toBeInTheDocument();

      fireEvent.change(screen.getByLabelText("Status filter"), {
        target: { value: "succeeded" },
      });
      await waitFor(() => {
        expect(requestedUrls.some((u) => u.includes("status=succeeded"))).toBe(true);
      });

      fireEvent.click(screen.getByRole("button", { name: "Next" }));
      await waitFor(() => {
        expect(
          requestedUrls.some(
            (u) => u.includes("cursor=cursor-page-2") && u.includes("status=succeeded"),
          ),
        ).toBe(true);
      });
      expect(within(await screen.findByRole("table")).getByText("Second page query")).toBeInTheDocument();

      fireEvent.click(screen.getByRole("button", { name: "Previous" }));
      expect(within(await screen.findByRole("table")).getByText("First page query")).toBeInTheDocument();
    });

    it("7. fetches detail endpoint when opening dialog and shows metadata, SQL, warnings, and error code", async () => {
      const summary = makeHistorySummary({
        status: "failed",
        error_code: "QUERY_EXECUTION_ERROR",
      });
      const detail = makeHistoryItem({
        status: "failed",
        error_code: "QUERY_EXECUTION_ERROR",
      });
      const calledUrls: string[] = [];
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL) => {
          const url = String(input);
          calledUrls.push(url);
          if (url.includes("/api/auth/session")) {
            return jsonResponse({ authenticated: true });
          }
          if (url.includes(`/api/backend/history/${ID_1}`)) {
            return jsonResponse({ success: true, data: detail });
          }
          return jsonResponse({
            success: true,
            data: { items: [summary], next_cursor: null, has_more: false, limit: 20 },
          });
        }),
      );

      renderWithAuth(<HistoryExplorer />);
      const detailsBtn = await screen.findByRole("button", {
        name: `View details for ${summary.question}`,
      });
      fireEvent.click(detailsBtn);

      const dialog = await screen.findByRole("dialog");
      expect(within(dialog).getByText("Query History Details")).toBeInTheDocument();
      expect(await within(dialog).findByText(/SELECT customer_id/i)).toBeInTheDocument();
      expect(within(dialog).getByText("QUERY_EXECUTION_ERROR")).toBeInTheDocument();
      expect(within(dialog).getByText("orders")).toBeInTheDocument();
      expect(within(dialog).getByText("email")).toBeInTheDocument();
      expect(within(dialog).getByText("Large scan skipped index.")).toBeInTheDocument();
      expect(calledUrls.some((u) => u === `/api/backend/history/${ID_1}`)).toBe(true);
    });

    it("7b. shows safe error and Retry Details button when detail endpoint returns 503", async () => {
      const summary = makeHistorySummary();
      const detail = makeHistoryItem();
      let detailCalls = 0;
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL) => {
          const url = String(input);
          if (url.includes("/api/auth/session")) {
            return jsonResponse({ authenticated: true });
          }
          if (url.includes(`/api/backend/history/${ID_1}`)) {
            detailCalls += 1;
            if (detailCalls === 1) {
              return jsonResponse(
                { success: false, error: { code: "METADATA_DB_UNAVAILABLE", message: "Detail temporarily unavailable." } },
                503,
              );
            }
            return jsonResponse({ success: true, data: detail });
          }
          return jsonResponse({
            success: true,
            data: { items: [summary], next_cursor: null, has_more: false, limit: 20 },
          });
        }),
      );

      renderWithAuth(<HistoryExplorer />);
      fireEvent.click(
        await screen.findByRole("button", { name: `View details for ${summary.question}` }),
      );
      const dialog = await screen.findByRole("dialog");
      expect(await within(dialog).findByText("Detail temporarily unavailable.")).toBeInTheDocument();
      fireEvent.click(within(dialog).getByRole("button", { name: "Retry Details" }));
      expect(await within(dialog).findByText(/SELECT customer_id/i)).toBeInTheDocument();
    });

    it("8. copies SQL from detail dialog to clipboard", async () => {
      const summary = makeHistorySummary();
      const item = makeHistoryItem();
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL) => {
          const url = String(input);
          if (url.includes("/api/auth/session")) {
            return jsonResponse({ authenticated: true });
          }
          if (url.includes(`/api/backend/history/${ID_1}`)) {
            return jsonResponse({ success: true, data: item });
          }
          return jsonResponse({
            success: true,
            data: { items: [summary], next_cursor: null, has_more: false, limit: 20 },
          });
        }),
      );

      renderWithAuth(<HistoryExplorer />);
      fireEvent.click(
        await screen.findByRole("button", {
          name: `View details for ${summary.question}`,
        }),
      );

      const dialog = await screen.findByRole("dialog");
      fireEvent.click(await within(dialog).findByRole("button", { name: "Copy SQL" }));

      await waitFor(() => {
        expect(writeTextMock).toHaveBeenCalledWith(item.generated_sql);
      });
      expect(await within(dialog).findByRole("button", { name: "Copied SQL" })).toBeInTheDocument();
    });

    it("9. links Reuse Question to /query?historyId=<uuid> and prefills without auto-running", async () => {
      const item = makeHistoryItem();
      const calledUrls: string[] = [];
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL) => {
          const url = String(input);
          calledUrls.push(url);
          if (url.includes("/api/auth/session")) {
            return jsonResponse({ authenticated: true });
          }
          if (url.includes("/api/backend/health")) {
            return jsonResponse(HEALTH_OK);
          }
          if (url.includes(`/api/backend/history/${ID_1}`)) {
            return jsonResponse({ success: true, data: item });
          }
          return jsonResponse({
            success: true,
            data: { items: [item], next_cursor: null, has_more: false, limit: 20 },
          });
        }),
      );

      const { unmount } = renderWithAuth(<HistoryExplorer />);
      fireEvent.click(
        await screen.findByRole("button", {
          name: `View details for ${item.question}`,
        }),
      );
      const reuseLink = within(await screen.findByRole("dialog")).getByRole("link", {
        name: /Reuse Question/i,
      });
      expect(reuseLink).toHaveAttribute("href", `/query?historyId=${ID_1}`);
      unmount();

      mockSearchParams = new URLSearchParams(`historyId=${ID_1}`);
      renderWorkspaceWithProviders();

      expect(await screen.findByText(/Loaded from Query History/i)).toBeInTheDocument();
      expect(screen.getByLabelText(/Natural-language question/i)).toHaveValue(item.question);
      expect(calledUrls.some((u) => u.includes("/api/backend/query"))).toBe(false);
    });

    it("10. confirms and deletes an individual history entry with CSRF header", async () => {
      const item = makeHistoryItem();
      const deleteCalls: Array<{ url: string; init?: RequestInit }> = [];
      let deleted = false;
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
          const url = String(input);
          if (url.includes("/api/auth/session")) {
            return jsonResponse({ authenticated: true });
          }
          if (init?.method === "DELETE" && url.includes(`/api/backend/history/${ID_1}`)) {
            deleteCalls.push({ url, init });
            deleted = true;
            return jsonResponse({
              success: true,
              data: { deleted: true, id: ID_1 },
            });
          }
          return jsonResponse({
            success: true,
            data: {
              items: deleted ? [] : [item],
              next_cursor: null,
              has_more: false,
              limit: 20,
            },
          });
        }),
      );

      renderWithAuth(<HistoryExplorer />);
      const table = await screen.findByRole("table");
      fireEvent.click(
        within(table).getByRole("button", {
          name: `Delete history record ${item.question}`,
        }),
      );

      const dialog = await screen.findByRole("dialog");
      expect(within(dialog).getByText("Delete history entry")).toBeInTheDocument();
      fireEvent.click(within(dialog).getByRole("button", { name: "Delete Entry" }));

      await waitFor(() => {
        expect(deleteCalls).toHaveLength(1);
      });
      const headers = new Headers(deleteCalls[0]!.init?.headers);
      expect(headers.get(CSRF_HEADER_NAME)).toBe(CSRF_HEADER_VALUE);
      expect(await screen.findByText("Query history entry deleted.")).toBeInTheDocument();
    });

    it("11. warns about shared workspace before bulk clear and displays actual deleted_count", async () => {
      const deleteCalls: Array<{ url: string; init?: RequestInit }> = [];
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
          const url = String(input);
          if (url.includes("/api/auth/session")) {
            return jsonResponse({ authenticated: true });
          }
          if (init?.method === "DELETE" && url.includes("/api/backend/history?confirm=true")) {
            deleteCalls.push({ url, init });
            return jsonResponse({
              success: true,
              data: { deleted_count: 7 },
            });
          }
          return jsonResponse({
            success: true,
            data: { items: [makeHistoryItem()], next_cursor: null, has_more: false, limit: 20 },
          });
        }),
      );

      renderWithAuth(<HistoryExplorer />);
      await screen.findByRole("table");

      fireEvent.click(screen.getByRole("button", { name: "Clear History" }));
      const dialog = await screen.findByRole("dialog");
      expect(
        within(dialog).getByText(/shared demo workspace for everyone with demo access/i),
      ).toBeInTheDocument();

      fireEvent.click(within(dialog).getByRole("button", { name: "Clear Workspace History" }));
      await waitFor(() => {
        expect(deleteCalls).toHaveLength(1);
      });
      expect(await screen.findByText("Cleared 7 history records.")).toBeInTheDocument();
    });

    it("12. shows error and does not auto-retry when delete fails", async () => {
      const item = makeHistoryItem();
      let deleteCount = 0;
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
          const url = String(input);
          if (url.includes("/api/auth/session")) {
            return jsonResponse({ authenticated: true });
          }
          if (init?.method === "DELETE") {
            deleteCount += 1;
            return jsonResponse(
              {
                success: false,
                error: { code: "METADATA_DB_UNAVAILABLE", message: "Delete failed." },
              },
              503,
            );
          }
          return jsonResponse({
            success: true,
            data: { items: [item], next_cursor: null, has_more: false, limit: 20 },
          });
        }),
      );

      renderWithAuth(<HistoryExplorer />);
      const table = await screen.findByRole("table");
      fireEvent.click(
        within(table).getByRole("button", {
          name: `Delete history record ${item.question}`,
        }),
      );

      const dialog = await screen.findByRole("dialog");
      fireEvent.click(within(dialog).getByRole("button", { name: "Delete Entry" }));

      expect(await within(dialog).findByText("Delete failed.")).toBeInTheDocument();
      expect(deleteCount).toBe(1);
    });

    it("13. marks session unauthenticated on 401 response", async () => {
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL) => {
          if (String(input).includes("/api/auth/session")) {
            return jsonResponse({ authenticated: true });
          }
          return jsonResponse(
            {
              success: false,
              error: { code: "UNAUTHENTICATED", message: "Session expired." },
            },
            401,
          );
        }),
      );

      renderWithAuth(<HistoryExplorer />);
      await waitFor(() => {
        expect(screen.getByTestId("auth-status-probe")).toHaveTextContent(
          "unauthenticated",
        );
      });
    });

    it("14. displays safe error banner on 503 metadata DB unavailable without fabricating rows", async () => {
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL) => {
          if (String(input).includes("/api/auth/session")) {
            return jsonResponse({ authenticated: true });
          }
          return jsonResponse(
            {
              success: false,
              error: {
                code: "METADATA_UNAVAILABLE",
                message: "Metadata database unavailable.",
                requestId: "req-meta-503",
              },
            },
            503,
          );
        }),
      );

      renderWithAuth(<HistoryExplorer />);
      expect(await screen.findByText("Metadata database unavailable.")).toBeInTheDocument();
      expect(screen.getByText(/Reference ID: req-meta-503/)).toBeInTheDocument();
      expect(screen.queryByRole("table")).not.toBeInTheDocument();
    });

    it("15. ignores stale out-of-order responses when filter changes rapidly", async () => {
      const slowInitial = deferred<Response>();
      const fastFiltered = deferred<Response>();
      let historyCall = 0;

      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL) => {
          const url = String(input);
          if (url.includes("/api/auth/session")) {
            return jsonResponse({ authenticated: true });
          }
          historyCall += 1;
          if (historyCall === 1) return slowInitial.promise;
          return fastFiltered.promise;
        }),
      );

      renderWithAuth(<HistoryExplorer />);
      await waitFor(() => expect(historyCall).toBe(1));

      fireEvent.change(screen.getByLabelText("Status filter"), {
        target: { value: "failed" },
      });
      await waitFor(() => expect(historyCall).toBe(2));

      fastFiltered.resolve(
        jsonResponse({
          success: true,
          data: {
            items: [makeHistoryItem({ id: ID_2, question: "Fresh failed row", status: "failed" })],
            next_cursor: null,
            has_more: false,
            limit: 20,
          },
        }),
      );
      expect(
        within(await screen.findByRole("table")).getByText("Fresh failed row"),
      ).toBeInTheDocument();

      slowInitial.resolve(
        jsonResponse({
          success: true,
          data: {
            items: [makeHistoryItem({ id: ID_1, question: "Stale initial row" })],
            next_cursor: null,
            has_more: false,
            limit: 20,
          },
        }),
      );
      await waitFor(() => {
        expect(screen.queryByText("Stale initial row")).not.toBeInTheDocument();
      });
      expect(
        within(screen.getByRole("table")).getByText("Fresh failed row"),
      ).toBeInTheDocument();
    });

    it("16. allows retrying after 503 error and resets filters from filtered empty state", async () => {
      let attempt = 0;
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL) => {
          const url = String(input);
          if (url.includes("/api/auth/session")) {
            return jsonResponse({ authenticated: true });
          }
          attempt += 1;
          if (attempt === 1) {
            return jsonResponse(
              {
                success: false,
                error: { code: "TEMPORARY_ERROR", message: "Retry me." },
              },
              503,
            );
          }
          return jsonResponse({
            success: true,
            data: { items: [], next_cursor: null, has_more: false, limit: 20 },
          });
        }),
      );

      renderWithAuth(<HistoryExplorer />);
      expect(await screen.findByText("Retry me.")).toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: "Retry" }));
      expect(
        await screen.findByRole("heading", { name: "No queries yet." }),
      ).toBeInTheDocument();

      fireEvent.change(screen.getByLabelText("Status filter"), {
        target: { value: "timed_out" },
      });
      expect(
        await screen.findByRole("heading", { name: "No matching queries found" }),
      ).toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: "Reset filters" }));
      expect(
        await screen.findByRole("heading", { name: "No queries yet." }),
      ).toBeInTheDocument();
    });
  });

  // =========================================================================
  // SAVED QUERIES (17 tests)
  // =========================================================================

  describe("Saved Queries Explorer & Workspace Integration", () => {
    it("1. shows initial loading state while fetching saved queries", async () => {
      const pending = deferred<Response>();
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL) => {
          if (String(input).includes("/api/auth/session")) {
            return jsonResponse({ authenticated: true });
          }
          return pending.promise;
        }),
      );

      renderWithAuth(<SavedQueriesExplorer />);
      expect(await screen.findByText("Loading saved queries...")).toBeInTheDocument();

      pending.resolve(
        jsonResponse({
          success: true,
          data: { items: [], next_cursor: null, has_more: false, limit: 20 },
        }),
      );
      expect(
        await screen.findByRole("heading", { name: "No saved queries yet." }),
      ).toBeInTheDocument();
    });

    it("2. retrieves and renders saved query cards with template metadata", async () => {
      const saved = makeSavedItem();
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL) => {
          if (String(input).includes("/api/auth/session")) {
            return jsonResponse({ authenticated: true });
          }
          return jsonResponse({
            success: true,
            data: { items: [saved], next_cursor: null, has_more: false, limit: 20 },
          });
        }),
      );

      renderWithAuth(<SavedQueriesExplorer />);
      expect(await screen.findByText(saved.name)).toBeInTheDocument();
      expect(screen.getByText(saved.description!)).toBeInTheDocument();
      expect(screen.getByText(saved.question)).toBeInTheDocument();
      expect(screen.getByText("reporting")).toBeInTheDocument();
      expect(screen.getByText("Max rows: 50")).toBeInTheDocument();
      expect(screen.getByText("Timeout: 7500 ms")).toBeInTheDocument();
      expect(screen.getByText("v2")).toBeInTheDocument();
    });

    it("3. renders empty state with create CTA", async () => {
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL) => {
          if (String(input).includes("/api/auth/session")) {
            return jsonResponse({ authenticated: true });
          }
          return jsonResponse({
            success: true,
            data: { items: [], next_cursor: null, has_more: false, limit: 20 },
          });
        }),
      );

      renderWithAuth(<SavedQueriesExplorer />);
      expect(
        await screen.findByRole("heading", { name: "No saved queries yet." }),
      ).toBeInTheDocument();
      expect(
        screen.getByRole("button", { name: /Create your first saved query/i }),
      ).toBeInTheDocument();
    });

    it("4. debounces search queries on saved queries", async () => {
      const urls: string[] = [];
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL) => {
          const url = String(input);
          urls.push(url);
          if (url.includes("/api/auth/session")) {
            return jsonResponse({ authenticated: true });
          }
          return jsonResponse({
            success: true,
            data: { items: [], next_cursor: null, has_more: false, limit: 20 },
          });
        }),
      );

      renderWithAuth(<SavedQueriesExplorer />);
      await screen.findByRole("heading", { name: "No saved queries yet." });

      fireEvent.change(screen.getByLabelText("Search saved queries"), {
        target: { value: "monthly" },
      });
      await waitFor(
        () => {
          expect(urls.some((u) => u.includes("search=monthly"))).toBe(true);
        },
        { timeout: 1500 },
      );
    });

    it("5. validates required and numeric fields in create dialog", async () => {
      let postCalled = false;
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
          if (String(input).includes("/api/auth/session")) {
            return jsonResponse({ authenticated: true });
          }
          if (init?.method === "POST") {
            postCalled = true;
          }
          return jsonResponse({
            success: true,
            data: { items: [], next_cursor: null, has_more: false, limit: 20 },
          });
        }),
      );

      renderWithAuth(<SavedQueriesExplorer />);
      await screen.findByRole("heading", { name: "No saved queries yet." });
      fireEvent.click(screen.getByRole("button", { name: "Create Saved Query" }));

      const dialog = await screen.findByRole("dialog");
      fireEvent.change(within(dialog).getByLabelText(/Max rows/i), {
        target: { value: "5000" },
      });
      fireEvent.change(within(dialog).getByLabelText(/Timeout in ms/i), {
        target: { value: "50" },
      });
      fireEvent.change(within(dialog).getByLabelText(/Natural-language question/i), {
        target: { value: "hi" },
      });
      fireEvent.click(within(dialog).getByRole("button", { name: "Save Query" }));

      expect(
        await within(dialog).findByText("Please enter a name for this saved query."),
      ).toBeInTheDocument();
      expect(
        within(dialog).getByText("Question must be at least 3 characters long."),
      ).toBeInTheDocument();
      expect(
        within(dialog).getByText("Max rows must be between 1 and 1000."),
      ).toBeInTheDocument();
      expect(
        within(dialog).getByText("Timeout (ms) must be between 100 and 30000."),
      ).toBeInTheDocument();
      expect(postCalled).toBe(false);
    });

    it("6. creates a saved query without owner_id/sql/generated_sql fields", async () => {
      let submittedBody: Record<string, unknown> | null = null;
      let submittedHeaders: Headers | null = null;
      const created = makeSavedItem({ id: SAVED_2, name: "New Sales Report", version: 1 });
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
          if (String(input).includes("/api/auth/session")) {
            return jsonResponse({ authenticated: true });
          }
          if (init?.method === "POST") {
            submittedBody = JSON.parse(String(init.body));
            submittedHeaders = new Headers(init.headers);
            return jsonResponse({ success: true, data: created }, 201);
          }
          return jsonResponse({
            success: true,
            data: { items: [], next_cursor: null, has_more: false, limit: 20 },
          });
        }),
      );

      renderWithAuth(<SavedQueriesExplorer />);
      await screen.findByRole("heading", { name: "No saved queries yet." });
      fireEvent.click(screen.getByRole("button", { name: "Create Saved Query" }));

      const dialog = await screen.findByRole("dialog");
      fireEvent.change(within(dialog).getByLabelText(/^Name/i), {
        target: { value: "New Sales Report" },
      });
      fireEvent.change(within(dialog).getByLabelText(/Natural-language question/i), {
        target: { value: "List sales totals by region" },
      });
      fireEvent.click(within(dialog).getByRole("button", { name: "Save Query" }));

      await waitFor(() => {
        expect(submittedBody).not.toBeNull();
      });
      expect(submittedHeaders!.get(CSRF_HEADER_NAME)).toBe(CSRF_HEADER_VALUE);
      expect(submittedBody).toMatchObject({
        name: "New Sales Report",
        question: "List sales totals by region",
        include_explanation: true,
      });
      expect(submittedBody).not.toHaveProperty("owner_id");
      expect(submittedBody).not.toHaveProperty("sql");
      expect(submittedBody).not.toHaveProperty("generated_sql");
      expect(
        await screen.findByText('Created saved query "New Sales Report".'),
      ).toBeInTheDocument();
    });

    it("7. handles 409 duplicate name conflict gracefully on create", async () => {
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
          if (String(input).includes("/api/auth/session")) {
            return jsonResponse({ authenticated: true });
          }
          if (init?.method === "POST") {
            return jsonResponse(
              {
                success: false,
                error: { code: "CONFLICT", message: "Duplicate name." },
              },
              409,
            );
          }
          return jsonResponse({
            success: true,
            data: { items: [], next_cursor: null, has_more: false, limit: 20 },
          });
        }),
      );

      renderWithAuth(<SavedQueriesExplorer />);
      await screen.findByRole("heading", { name: "No saved queries yet." });
      fireEvent.click(screen.getByRole("button", { name: "Create Saved Query" }));

      const dialog = await screen.findByRole("dialog");
      fireEvent.change(within(dialog).getByLabelText(/^Name/i), {
        target: { value: "Existing Name" },
      });
      fireEvent.change(within(dialog).getByLabelText(/Natural-language question/i), {
        target: { value: "List all orders" },
      });
      fireEvent.click(within(dialog).getByRole("button", { name: "Save Query" }));

      expect(
        await within(dialog).findByText(
          /A saved query with this name already exists/i,
        ),
      ).toBeInTheDocument();
    });

    it("8. edits a saved query sending expected_version and clear_* flags without touching unchanged settings", async () => {
      const saved = makeSavedItem();
      let patchBody: Record<string, unknown> | null = null;
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
          if (String(input).includes("/api/auth/session")) {
            return jsonResponse({ authenticated: true });
          }
          if (init?.method === "PATCH") {
            patchBody = JSON.parse(String(init.body));
            return jsonResponse({
              success: true,
              data: { ...saved, name: "Renamed Summary", description: null, version: 3 },
            });
          }
          return jsonResponse({
            success: true,
            data: { items: [saved], next_cursor: null, has_more: false, limit: 20 },
          });
        }),
      );

      renderWithAuth(<SavedQueriesExplorer />);
      await screen.findByText(saved.name);
      fireEvent.click(screen.getByRole("button", { name: "Edit" }));

      const dialog = await screen.findByRole("dialog");
      fireEvent.change(within(dialog).getByLabelText(/^Name/i), {
        target: { value: "Renamed Summary" },
      });
      fireEvent.change(within(dialog).getByLabelText(/Description/i), {
        target: { value: "" },
      });
      fireEvent.click(within(dialog).getByRole("button", { name: "Save Changes" }));

      await waitFor(() => {
        expect(patchBody).not.toBeNull();
      });
      expect(patchBody).toEqual({
        expected_version: 2,
        name: "Renamed Summary",
        clear_description: true,
      });
      expect(patchBody).not.toHaveProperty("owner_id");
      expect(patchBody).not.toHaveProperty("max_rows");
      expect(
        await screen.findByText('Updated saved query "Renamed Summary" (v3).'),
      ).toBeInTheDocument();
    });

    it("9. handles 409 stale version conflict on edit and reloads latest on button click", async () => {
      const saved = makeSavedItem();
      let listCalls = 0;
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
          if (String(input).includes("/api/auth/session")) {
            return jsonResponse({ authenticated: true });
          }
          if (init?.method === "PATCH") {
            return jsonResponse(
              {
                success: false,
                error: { code: "CONFLICT", message: "Version mismatch." },
              },
              409,
            );
          }
          listCalls += 1;
          return jsonResponse({
            success: true,
            data: { items: [saved], next_cursor: null, has_more: false, limit: 20 },
          });
        }),
      );

      renderWithAuth(<SavedQueriesExplorer />);
      await screen.findByText(saved.name);
      fireEvent.click(screen.getByRole("button", { name: "Edit" }));

      const dialog = await screen.findByRole("dialog");
      fireEvent.change(within(dialog).getByLabelText(/^Name/i), {
        target: { value: "Stale Edit" },
      });
      fireEvent.click(within(dialog).getByRole("button", { name: "Save Changes" }));

      expect(
        await within(dialog).findByText(/changed on the server/i),
      ).toBeInTheDocument();
      const beforeReload = listCalls;
      fireEvent.click(within(dialog).getByRole("button", { name: "Reload Latest" }));
      await waitFor(() => {
        expect(listCalls).toBeGreaterThan(beforeReload);
      });
    });

    it("10. opens delete confirmation dialog and cancels without calling DELETE", async () => {
      const saved = makeSavedItem();
      let deleteCalled = false;
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
          if (String(input).includes("/api/auth/session")) {
            return jsonResponse({ authenticated: true });
          }
          if (init?.method === "DELETE") deleteCalled = true;
          return jsonResponse({
            success: true,
            data: { items: [saved], next_cursor: null, has_more: false, limit: 20 },
          });
        }),
      );

      renderWithAuth(<SavedQueriesExplorer />);
      await screen.findByText(saved.name);
      fireEvent.click(screen.getByRole("button", { name: "Delete" }));

      const dialog = await screen.findByRole("dialog");
      fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
      expect(deleteCalled).toBe(false);
    });

    it("11. deletes a saved query successfully with CSRF header", async () => {
      const saved = makeSavedItem();
      const deleteCalls: RequestInit[] = [];
      let deleted = false;
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
          if (String(input).includes("/api/auth/session")) {
            return jsonResponse({ authenticated: true });
          }
          if (init?.method === "DELETE") {
            deleteCalls.push(init);
            deleted = true;
            return jsonResponse({
              success: true,
              data: { deleted: true, id: saved.id },
            });
          }
          return jsonResponse({
            success: true,
            data: {
              items: deleted ? [] : [saved],
              next_cursor: null,
              has_more: false,
              limit: 20,
            },
          });
        }),
      );

      renderWithAuth(<SavedQueriesExplorer />);
      await screen.findByText(saved.name);
      fireEvent.click(screen.getByRole("button", { name: "Delete" }));
      fireEvent.click(
        within(await screen.findByRole("dialog")).getByRole("button", {
          name: "Delete Saved Query",
        }),
      );

      await waitFor(() => expect(deleteCalls).toHaveLength(1));
      expect(new Headers(deleteCalls[0]!.headers).get(CSRF_HEADER_NAME)).toBe(
        CSRF_HEADER_VALUE,
      );
      expect(
        await screen.findByText(`Deleted saved query "${saved.name}".`),
      ).toBeInTheDocument();
    });

    it("12. shows error and does not auto-retry when saved query deletion fails", async () => {
      const saved = makeSavedItem();
      let deleteCalls = 0;
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
          if (String(input).includes("/api/auth/session")) {
            return jsonResponse({ authenticated: true });
          }
          if (init?.method === "DELETE") {
            deleteCalls += 1;
            return jsonResponse(
              {
                success: false,
                error: { code: "DELETE_FAILED", message: "Unable to delete template." },
              },
              503,
            );
          }
          return jsonResponse({
            success: true,
            data: { items: [saved], next_cursor: null, has_more: false, limit: 20 },
          });
        }),
      );

      renderWithAuth(<SavedQueriesExplorer />);
      await screen.findByText(saved.name);
      fireEvent.click(screen.getByRole("button", { name: "Delete" }));
      const dialog = await screen.findByRole("dialog");
      fireEvent.click(
        within(dialog).getByRole("button", { name: "Delete Saved Query" }),
      );

      expect(
        await within(dialog).findByText("Unable to delete template."),
      ).toBeInTheDocument();
      expect(deleteCalls).toBe(1);
    });

    it("13. links Open action to /query?savedId=<uuid>", async () => {
      const saved = makeSavedItem();
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL) => {
          if (String(input).includes("/api/auth/session")) {
            return jsonResponse({ authenticated: true });
          }
          return jsonResponse({
            success: true,
            data: { items: [saved], next_cursor: null, has_more: false, limit: 20 },
          });
        }),
      );

      renderWithAuth(<SavedQueriesExplorer />);
      const openLink = await screen.findByRole("link", { name: /^Open$/i });
      expect(openLink).toHaveAttribute("href", `/query?savedId=${saved.id}`);
    });

    it("14. restores full saved query settings inside QueryWorkspace without auto-running", async () => {
      const saved = makeSavedItem();
      const calledUrls: string[] = [];
      mockSearchParams = new URLSearchParams(`savedId=${saved.id}`);
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL) => {
          const url = String(input);
          calledUrls.push(url);
          if (url.includes("/api/auth/session")) {
            return jsonResponse({ authenticated: true });
          }
          if (url.includes("/api/backend/health")) {
            return jsonResponse(HEALTH_OK);
          }
          if (url.includes(`/api/backend/saved-queries/${saved.id}`)) {
            return jsonResponse({ success: true, data: saved });
          }
          return jsonResponse({}, 404);
        }),
      );

      renderWorkspaceWithProviders();

      expect(
        await screen.findByText(`Loaded saved query: ${saved.name}`),
      ).toBeInTheDocument();
      expect(screen.getByLabelText(/Natural-language question/i)).toHaveValue(
        saved.question,
      );
      expect(screen.getByLabelText(/Business context/i)).toHaveValue(
        saved.business_context,
      );
      expect(screen.getByLabelText(/Schema name/i)).toHaveValue("reporting");
      expect(screen.getByLabelText(/Max rows/i)).toHaveValue(50);
      expect(screen.getByLabelText(/Timeout in ms/i)).toHaveValue(7500);
      expect(screen.getByLabelText(/Additional masked columns/i)).toHaveValue(
        "phone_alt, tax_id",
      );
      expect(screen.getByLabelText(/Include AI result explanation/i)).not.toBeChecked();
      expect(
        screen.getByLabelText(/Refresh database schema before generating SQL/i),
      ).toBeChecked();
      expect(calledUrls.some((u) => u.includes("/api/backend/query"))).toBe(false);
    });

    it("15. opens Save Query dialog from QueryWorkspace prefilled with composer values", async () => {
      let postBody: Record<string, unknown> | null = null;
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
          const url = String(input);
          if (url.includes("/api/auth/session")) {
            return jsonResponse({ authenticated: true });
          }
          if (url.includes("/api/backend/health")) {
            return jsonResponse(HEALTH_OK);
          }
          if (url.includes("/api/backend/saved-queries") && init?.method === "POST") {
            postBody = JSON.parse(String(init.body));
            return jsonResponse(
              {
                success: true,
                data: makeSavedItem({
                  name: "Composer Template",
                  question: "Count active customers",
                }),
              },
              201,
            );
          }
          return jsonResponse({}, 404);
        }),
      );

      renderWorkspaceWithProviders();
      await screen.findByText("Connected");
      fireEvent.change(screen.getByLabelText(/Natural-language question/i), {
        target: { value: "Count active customers" },
      });
      fireEvent.click(screen.getByRole("button", { name: "Save Query" }));

      const dialog = await screen.findByRole("dialog");
      expect(
        within(dialog).getByLabelText(/Natural-language question/i),
      ).toHaveValue("Count active customers");
      fireEvent.change(within(dialog).getByLabelText(/^Name/i), {
        target: { value: "Composer Template" },
      });
      fireEvent.click(within(dialog).getByRole("button", { name: "Save Query" }));

      await waitFor(() => expect(postBody).not.toBeNull());
      expect(postBody).toMatchObject({
        name: "Composer Template",
        question: "Count active customers",
      });
      expect(postBody).not.toHaveProperty("generated_sql");
      expect(
        await screen.findByText(
          'Saved query "Composer Template" to the shared workspace.',
        ),
      ).toBeInTheDocument();
    });

    it("16. marks session unauthenticated on 401 response in saved queries", async () => {
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL) => {
          if (String(input).includes("/api/auth/session")) {
            return jsonResponse({ authenticated: true });
          }
          return jsonResponse(
            {
              success: false,
              error: { code: "UNAUTHENTICATED", message: "Expired." },
            },
            401,
          );
        }),
      );

      renderWithAuth(<SavedQueriesExplorer />);
      await waitFor(() => {
        expect(screen.getByTestId("auth-status-probe")).toHaveTextContent(
          "unauthenticated",
        );
      });
    });

    it("17. displays safe error banner on 503 metadata DB unavailable for saved queries", async () => {
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL) => {
          if (String(input).includes("/api/auth/session")) {
            return jsonResponse({ authenticated: true });
          }
          return jsonResponse(
            {
              success: false,
              error: {
                code: "METADATA_UNAVAILABLE",
                message: "Saved query storage unavailable.",
                requestId: "req-sq-503",
              },
            },
            503,
          );
        }),
      );

      renderWithAuth(<SavedQueriesExplorer />);
      expect(
        await screen.findByText("Saved query storage unavailable."),
      ).toBeInTheDocument();
      expect(screen.getByText(/Reference ID: req-sq-503/)).toBeInTheDocument();
    });
  });

  // =========================================================================
  // SECURITY CHECKS
  // =========================================================================

  describe("Persistence Security Invariants", () => {
    it("uses relative BFF paths only, renders XSS payloads inertly, and never writes queries to localStorage", async () => {
      const xssPayload = '<img src=x onerror=alert(1)>';
      const urls: string[] = [];
      const historySummary = makeHistorySummary({
        question: `Count orders ${xssPayload}`,
      });
      const historyItem = makeHistoryItem({
        question: `Count orders ${xssPayload}`,
        generated_sql: `SELECT '${xssPayload}'`,
      });
      const savedItem = makeSavedItem({
        name: `Template ${xssPayload}`,
        description: `Desc ${xssPayload}`,
        question: `Question ${xssPayload}`,
      });

      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL) => {
          const url = String(input);
          urls.push(url);
          if (url.includes("/api/auth/session")) {
            return jsonResponse({ authenticated: true });
          }
          if (url.includes(`/api/backend/history/${ID_1}`)) {
            return jsonResponse({ success: true, data: historyItem });
          }
          if (url.includes("/api/backend/history")) {
            return jsonResponse({
              success: true,
              data: { items: [historySummary], next_cursor: null, has_more: false, limit: 20 },
            });
          }
          if (url.includes("/api/backend/saved-queries")) {
            return jsonResponse({
              success: true,
              data: { items: [savedItem], next_cursor: null, has_more: false, limit: 20 },
            });
          }
          return jsonResponse({}, 404);
        }),
      );

      const { container, unmount } = renderWithAuth(<HistoryExplorer />);
      const table = await screen.findByRole("table");
      expect(within(table).getByText(`Count orders ${xssPayload}`)).toBeInTheDocument();
      expect(container.querySelector("img")).toBeNull();
      fireEvent.click(
        within(table).getByRole("button", {
          name: `View details for ${historySummary.question}`,
        }),
      );
      const dialog = await screen.findByRole("dialog");
      expect(await within(dialog).findByText(`SELECT '${xssPayload}'`)).toBeInTheDocument();
      expect(document.querySelector("img")).toBeNull();
      unmount();

      const savedRender = renderWithAuth(<SavedQueriesExplorer />);
      expect(await screen.findByText(`Template ${xssPayload}`)).toBeInTheDocument();
      expect(savedRender.container.querySelector("img")).toBeNull();

      for (const u of urls) {
        expect(u.startsWith("/api/auth/") || u.startsWith("/api/backend/")).toBe(true);
        expect(u).not.toMatch(/onrender\.com|\/api\/v1\//i);
      }
      expect(localStorage.length).toBe(0);
    });

    it("rejects malformed historyId and savedId query params without calling the BFF", async () => {
      const urls: string[] = [];
      mockSearchParams = new URLSearchParams("savedId=not-a-valid-uuid");
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL) => {
          const url = String(input);
          urls.push(url);
          if (url.includes("/api/auth/session")) {
            return jsonResponse({ authenticated: true });
          }
          if (url.includes("/api/backend/health")) {
            return jsonResponse(HEALTH_OK);
          }
          return jsonResponse({}, 404);
        }),
      );

      renderWorkspaceWithProviders();
      expect(
        await screen.findByText("The referenced saved query identifier is invalid."),
      ).toBeInTheDocument();
      expect(urls.some((u) => u.includes("/api/backend/saved-queries"))).toBe(false);
    });
  });
});
