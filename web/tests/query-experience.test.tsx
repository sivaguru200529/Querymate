import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const replaceMock = vi.fn();

vi.mock("next/navigation", () => ({
  usePathname: () => "/query",
  useSearchParams: () => new URLSearchParams(),
  useRouter: () => ({
    replace: replaceMock,
    push: replaceMock,
    refresh: vi.fn(),
  }),
}));

import { AuthProvider } from "@/components/auth/auth-provider";
import { BackendHealthProvider } from "@/components/backend/backend-health-provider";
import { QueryWorkspace } from "@/components/query/query-workspace";
import { CSRF_HEADER_NAME, CSRF_HEADER_VALUE } from "@/lib/auth/client";
import type { QueryResponseDTO } from "@/lib/backend/types";

const HEALTH_OK = {
  success: true,
  data: {
    outcome: "healthy",
    backendReachable: true,
    overallStatus: "ok",
    database: { status: "ok", database: "querymate_db", error: null },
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

const SUCCEEDED_RESPONSE: QueryResponseDTO = {
  request_id: "req_q_1",
  status: "succeeded",
  question: "Show customer totals",
  sql: "SELECT name, name, email, active, total_spend, created_at FROM metrics",
  explanation_note: "Aggregated values using completed entries.",
  assumptions: ["Excluded cancelled rows."],
  clarification_question: null,
  validation: {
    is_valid: true,
    is_read_only_ast: true,
    is_schema_validated: true,
    referenced_tables: ["metrics"],
    warnings: ["SELECT includes large table scan."],
  },
  execution: {
    status: "succeeded",
    columns: [
      { name: "label", data_type: "text" },
      { name: "label", data_type: "text" },
      { name: "email", data_type: "character varying" },
      { name: "active", data_type: "boolean" },
      { name: "total_spend", data_type: "numeric" },
      { name: "created_at", data_type: "timestamp with time zone" },
    ],
    rows: [
      [
        "Alpha <img src=x onerror=alert(1)>",
        null,
        "[REDACTED]",
        true,
        "1234.56",
        "2026-12-30T08:00:00Z",
      ],
      ["Beta", "NULL", "[REDACTED]", false, 42, "2026-12-29T10:15:00Z"],
    ],
    metadata: {
      request_id: "req_q_1",
      database_name: "analytics_db",
      schema_name: "reporting",
      row_count: 2,
      truncated: true,
      max_rows: 2,
      timeout_ms: 4000,
      duration_ms: 18.4,
      executed_at: "2026-12-30T08:00:01Z",
      read_only_enforced: true,
    },
    masked_columns: ["email"],
  },
  explanation: {
    status: "explained",
    request_id: "req_q_1",
    summary: "Alpha leads spending with 1234.56.",
    key_observations: [
      "Alpha is active.",
      "Beta has a literal NULL label in the second column.",
    ],
    rows_provided_to_llm: 2,
    was_truncated_for_llm: true,
    masked_columns: ["email"],
    model: "gemini-3.5-flash-lite",
    usage_metadata: {
      input_tokens: 120,
      output_tokens: 40,
      total_tokens: 160,
    },
    error_message: null,
    created_at: "2026-12-30T08:00:02Z",
  },
  warnings: ["Result was truncated at max_rows=2."],
};

function renderWorkspace() {
  return render(
    <AuthProvider>
      <BackendHealthProvider>
        <QueryWorkspace />
      </BackendHealthProvider>
    </AuthProvider>,
  );
}

function makeBaseFetch(
  onQuery: (init?: RequestInit) => Promise<Response>,
) {
  return vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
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
    if (url.includes("/api/backend/query")) {
      return onQuery(init);
    }
    return new Response("{}", { status: 404 });
  });
}

describe("Stage 3.4 Query Experience", () => {
  beforeEach(() => {
    replaceMock.mockReset();
    window.localStorage.clear();
  });

  it("validates empty, short, non-alphanumeric, over-length, and query settings inputs before calling BFF", async () => {
    const querySpy = vi.fn(async () => new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", makeBaseFetch(querySpy));
    renderWorkspace();

    const textarea = await screen.findByLabelText(/Natural-language question/i);
    const submitBtn = screen.getByRole("button", { name: /Run Query/i });

    // Empty
    fireEvent.click(submitBtn);
    expect(
      await screen.findByText("Please enter a question to query the database."),
    ).toBeInTheDocument();

    // Too short
    fireEvent.change(textarea, { target: { value: "hi" } });
    fireEvent.click(submitBtn);
    expect(
      await screen.findByText("Question must be at least 3 characters long."),
    ).toBeInTheDocument();

    // Non-alphanumeric
    fireEvent.change(textarea, { target: { value: "???" } });
    fireEvent.click(submitBtn);
    expect(
      await screen.findByText("Question must include letters or numbers."),
    ).toBeInTheDocument();

    // Too long
    fireEvent.change(textarea, { target: { value: "a".repeat(2001) } });
    fireEvent.click(submitBtn);
    expect(
      await screen.findByText("Question must not exceed 2000 characters."),
    ).toBeInTheDocument();

    // Settings validation
    fireEvent.change(textarea, { target: { value: "Valid question text" } });
    fireEvent.click(screen.getByRole("button", { name: /Query settings/i }));
    fireEvent.change(screen.getByLabelText(/Max rows/i), {
      target: { value: "1001" },
    });
    fireEvent.change(screen.getByLabelText(/Timeout in ms/i), {
      target: { value: "50" },
    });
    fireEvent.change(screen.getByLabelText(/Additional masked columns/i), {
      target: {
        value: Array.from({ length: 51 }, (_, i) => `col_${i}`).join(", "),
      },
    });
    fireEvent.change(screen.getByLabelText(/Business context/i), {
      target: { value: "b".repeat(2001) },
    });
    fireEvent.click(submitBtn);

    expect(
      await screen.findByText("Max rows must be between 1 and 1000."),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Timeout (ms) must be between 100 and 30000."),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Business context must not exceed 2000 characters."),
    ).toBeInTheDocument();
    expect(
      screen.getByText("You can specify at most 50 additional masked columns."),
    ).toBeInTheDocument();
    expect(querySpy).not.toHaveBeenCalled();
  });

  it("submits exact payload with CSRF headers, prevents duplicate submissions, renders SQL/table/explanation, supports copy & Ctrl+Enter", async () => {
    let resolveQuery!: (res: Response) => void;
    const queryCalls: RequestInit[] = [];
    const writeTextMock = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText: writeTextMock },
      configurable: true,
    });

    const fetchMock = makeBaseFetch((init) => {
      queryCalls.push(init ?? {});
      return new Promise<Response>((resolve) => {
        resolveQuery = resolve;
      });
    });
    vi.stubGlobal("fetch", fetchMock);
    renderWorkspace();

    const textarea = await screen.findByLabelText(/Natural-language question/i);
    fireEvent.change(textarea, { target: { value: "Show customer totals" } });
    fireEvent.change(screen.getByLabelText(/Business context/i), {
      target: { value: "  Exclude void rows  " },
    });
    fireEvent.click(screen.getByRole("button", { name: /Query settings/i }));
    fireEvent.change(screen.getByLabelText(/Max rows/i), {
      target: { value: "25" },
    });
    fireEvent.change(screen.getByLabelText(/Timeout in ms/i), {
      target: { value: "4000" },
    });
    fireEvent.change(screen.getByLabelText(/Schema name/i), {
      target: { value: "reporting" },
    });
    fireEvent.change(screen.getByLabelText(/Additional masked columns/i), {
      target: { value: "tax_id, email, tax_id" },
    });
    fireEvent.click(
      screen.getByLabelText(/Refresh database schema before generating SQL/i),
    );

    // Trigger via Ctrl+Enter and immediately try double-submit via click & key
    fireEvent.keyDown(textarea, { key: "Enter", ctrlKey: true });
    fireEvent.keyDown(textarea, { key: "Enter", ctrlKey: true });
    fireEvent.click(screen.getByRole("button", { name: /Running query/i }));

    expect(queryCalls).toHaveLength(1);
    expect(screen.getByRole("button", { name: /Running query/i })).toBeDisabled();
    expect(
      screen.getByText("Generating and executing your query..."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Cancel/i })).not.toBeInTheDocument();

    const sentHeaders = queryCalls[0]?.headers as Record<string, string>;
    expect(queryCalls[0]?.method).toBe("POST");
    expect(queryCalls[0]?.credentials).toBe("same-origin");
    expect(queryCalls[0]?.cache).toBe("no-store");
    expect(sentHeaders["Content-Type"]).toBe("application/json");
    expect(sentHeaders[CSRF_HEADER_NAME]).toBe(CSRF_HEADER_VALUE);
    expect(JSON.parse(String(queryCalls[0]?.body))).toEqual({
      question: "Show customer totals",
      business_context: "Exclude void rows",
      schema_name: "reporting",
      force_schema_refresh: true,
      max_rows: 25,
      timeout_ms: 4000,
      include_explanation: true,
      additional_masked_columns: ["tax_id", "email"],
    });

    resolveQuery(
      new Response(JSON.stringify({ success: true, data: SUCCEEDED_RESPONSE }), {
        status: 200,
        headers: { "X-Request-ID": "req_q_1" },
      }),
    );

    const outcomeHeading = await screen.findByRole("heading", {
      name: "Query Completed",
    });
    await waitFor(() => {
      expect(outcomeHeading).toHaveFocus();
    });

    // SQL panel & copy action
    expect(screen.getByText(SUCCEEDED_RESPONSE.sql!)).toBeInTheDocument();
    expect(screen.getByText("Read-only AST")).toBeInTheDocument();
    expect(screen.getByText("Schema validated")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Copy SQL" }));
    await waitFor(() => {
      expect(writeTextMock).toHaveBeenCalledWith(SUCCEEDED_RESPONSE.sql);
    });
    expect(
      await screen.findByRole("button", { name: "Copied SQL" }),
    ).toBeInTheDocument();

    // Dynamic positional table (duplicate columns + XSS inert + NULL vs "NULL" + REDACTED)
    const table = screen.getByRole("table");
    expect(table.querySelector("caption")).toBeInTheDocument();
    expect(table.querySelector("img")).toBeNull();
    const headers = within(table).getAllByRole("columnheader");
    expect(headers).toHaveLength(6);
    expect(
      within(table).getByText("Alpha <img src=x onerror=alert(1)>"),
    ).toBeInTheDocument();
    expect(within(table).getAllByText("[REDACTED]")).toHaveLength(2);
    expect(within(table).getAllByText("NULL")).toHaveLength(2);
    expect(within(table).getByText("1234.56")).toBeInTheDocument();
    expect(within(table).getByText("42")).toBeInTheDocument();
    expect(within(table).getByText("true")).toBeInTheDocument();

    // Metadata
    expect(screen.getByText("Truncated at 2 rows")).toBeInTheDocument();
    expect(screen.getByText("analytics_db.reporting")).toBeInTheDocument();
    expect(screen.getByText("18 ms")).toBeInTheDocument();
    expect(screen.getByText("Read-only enforced")).toBeInTheDocument();
    expect(screen.getByText("Request ID: req_q_1")).toBeInTheDocument();

    // Explanation
    expect(
      screen.getByText("Alpha leads spending with 1234.56."),
    ).toBeInTheDocument();
    expect(screen.getByText("Rows shared with AI: 2")).toBeInTheDocument();
    expect(
      screen.getByText("Sample truncated before explanation"),
    ).toBeInTheDocument();
    expect(screen.getByText("Tokens: 160")).toBeInTheDocument();

    // In-memory history only (nothing stored in localStorage)
    expect(screen.getByText("Recent in this session")).toBeInTheDocument();
    expect(window.localStorage.length).toBe(0);
  });

  it("renders empty results, non-generated outcomes, and all explanation variants honestly", async () => {
    const emptyResponse: QueryResponseDTO = {
      ...SUCCEEDED_RESPONSE,
      request_id: "req_empty",
      status: "empty",
      question: "Find zero matches",
      execution: {
        ...SUCCEEDED_RESPONSE.execution!,
        status: "empty",
        rows: [],
        metadata: {
          ...SUCCEEDED_RESPONSE.execution!.metadata,
          request_id: "req_empty",
          row_count: 0,
          truncated: false,
        },
      },
      explanation: {
        status: "unavailable",
        request_id: "req_empty",
        summary: null,
        key_observations: [],
        rows_provided_to_llm: 0,
        was_truncated_for_llm: false,
        masked_columns: [],
        model: null,
        usage_metadata: null,
        error_message: "AI explanation temporarily unavailable.",
        created_at: "2026-12-30T08:01:00Z",
      },
    };

    const ambiguousResponse: QueryResponseDTO = {
      request_id: "req_ambig",
      status: "ambiguous",
      question: "Show top items",
      sql: null,
      explanation_note: "Multiple metrics could define top.",
      assumptions: [],
      clarification_question: "Rank by revenue or quantity sold?",
      validation: null,
      execution: null,
      explanation: null,
      warnings: [],
    };

    const skippedResponse: QueryResponseDTO = {
      ...emptyResponse,
      request_id: "req_skip",
      question: "No explanation query",
      explanation: {
        ...emptyResponse.explanation!,
        status: "skipped",
        request_id: "req_skip",
        error_message: null,
      },
    };

    const unsupportedResponse: QueryResponseDTO = {
      request_id: "req_unsup",
      status: "unsupported",
      question: "Delete old rows",
      sql: null,
      explanation_note: "Write operations are not supported.",
      assumptions: [],
      clarification_question: null,
      validation: null,
      execution: null,
      explanation: null,
      warnings: [],
    };

    const insufficientSchemaResponse: QueryResponseDTO = {
      request_id: "req_insuff",
      status: "insufficient_schema",
      question: "Show employee salaries",
      sql: null,
      explanation_note: "No employee or salary table exists in this schema.",
      assumptions: [],
      clarification_question: null,
      validation: null,
      execution: null,
      explanation: null,
      warnings: [],
    };

    const fetchQueue = [
      emptyResponse,
      ambiguousResponse,
      skippedResponse,
      unsupportedResponse,
      insufficientSchemaResponse,
    ];
    let idx = 0;

    vi.stubGlobal(
      "fetch",
      makeBaseFetch(async () => {
        const next = fetchQueue[idx++];
        return new Response(JSON.stringify({ success: true, data: next }), {
          status: 200,
        });
      }),
    );

    renderWorkspace();
    const textarea = await screen.findByLabelText(/Natural-language question/i);
    const submitBtn = screen.getByRole("button", { name: /Run Query/i });

    // Empty + explanation unavailable
    fireEvent.change(textarea, { target: { value: "Find zero matches" } });
    fireEvent.click(submitBtn);
    expect(
      await screen.findByText("No matching rows returned"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("AI explanation temporarily unavailable."),
    ).toBeInTheDocument();

    // Ambiguous
    fireEvent.change(textarea, { target: { value: "Show top items" } });
    fireEvent.click(submitBtn);
    expect(
      await screen.findByRole("heading", { name: "Clarification Needed" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Rank by revenue or quantity sold?"),
    ).toBeInTheDocument();

    // Skipped explanation
    fireEvent.change(textarea, { target: { value: "No explanation query" } });
    fireEvent.click(submitBtn);
    expect(
      await screen.findByText(
        "Result explanation was skipped for this query request.",
      ),
    ).toBeInTheDocument();

    // Unsupported
    fireEvent.change(textarea, { target: { value: "Delete old rows" } });
    fireEvent.click(submitBtn);
    expect(
      await screen.findByRole("heading", { name: "Question Not Supported" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Write operations are not supported."),
    ).toBeInTheDocument();

    // Insufficient schema
    fireEvent.change(textarea, { target: { value: "Show employee salaries" } });
    fireEvent.click(submitBtn);
    expect(
      await screen.findByRole("heading", { name: "Insufficient Schema" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("No employee or salary table exists in this schema."),
    ).toBeInTheDocument();

    // Restore earlier empty result from in-memory session history
    fireEvent.click(screen.getByRole("button", { name: /Find zero matches/i }));
    expect(
      await screen.findByText("No matching rows returned"),
    ).toBeInTheDocument();
  });

  it("handles HTTP 400, 403, 404, 413, 422 (with issues), 429, 500, 502, 503, 504, network error, manual retry, and 401 expiry", async () => {
    const cases: Array<{
      makeResponse: () => Promise<Response>;
      expectedText: RegExp;
      expectedRequestId?: string;
      checkUnknown?: boolean;
      checkRetryAfter?: boolean;
    }> = [
      {
        makeResponse: async () =>
          new Response(
            JSON.stringify({
              success: false,
              error: {
                code: "INVALID_REQUEST",
                message: "Bad query parameters.",
                requestId: "req_400",
              },
            }),
            { status: 400 },
          ),
        expectedText: /Invalid request/i,
        expectedRequestId: "req_400",
      },
      {
        makeResponse: async () =>
          new Response(
            JSON.stringify({
              success: false,
              error: { code: "FORBIDDEN", message: "CSRF check failed." },
            }),
            { status: 403 },
          ),
        expectedText: /Access or verification error/i,
      },
      {
        makeResponse: async () =>
          new Response(
            JSON.stringify({
              success: false,
              error: { code: "NOT_FOUND", message: "Route unavailable." },
            }),
            { status: 404 },
          ),
        expectedText: /Resource unavailable/i,
      },
      {
        makeResponse: async () =>
          new Response(
            JSON.stringify({
              success: false,
              error: { code: "PAYLOAD_TOO_LARGE", message: "Payload too large." },
            }),
            { status: 413 },
          ),
        expectedText: /Request payload too large/i,
      },
      {
        makeResponse: async () =>
          new Response(
            JSON.stringify({
              success: false,
              error: {
                code: "SQL_VALIDATION_FAILED",
                message: "Generated SQL did not pass read-only schema validation.",
                requestId: "req_422",
                issues: [
                  {
                    code: "DISALLOWED_STATEMENT",
                    severity: "error",
                    message: "Only SELECT statements are allowed.",
                  },
                ],
              },
            }),
            { status: 422 },
          ),
        expectedText: /SQL validation rejected the query/i,
        expectedRequestId: "req_422",
      },
      {
        makeResponse: async () =>
          new Response(
            JSON.stringify({
              success: false,
              error: {
                code: "RATE_LIMITED",
                message: "Rate limit exceeded.",
                requestId: "req_429",
              },
            }),
            { status: 429, headers: { "Retry-After": "12" } },
          ),
        expectedText: /Rate limit reached/i,
        expectedRequestId: "req_429",
        checkRetryAfter: true,
      },
      {
        makeResponse: async () =>
          new Response(
            JSON.stringify({
              success: false,
              error: {
                code: "EXECUTION_FAILED",
                message: "Query execution failed safely.",
              },
            }),
            { status: 500 },
          ),
        expectedText: /Internal processing error/i,
      },
      {
        makeResponse: async () =>
          new Response(
            JSON.stringify({
              success: false,
              error: {
                code: "LLM_UPSTREAM_ERROR",
                message: "AI service returned an invalid response.",
              },
            }),
            { status: 502 },
          ),
        expectedText: /Backend service error/i,
      },
      {
        makeResponse: async () =>
          new Response(
            JSON.stringify({
              success: false,
              error: {
                code: "DATABASE_UNAVAILABLE",
                message: "Database service is currently unavailable.",
              },
            }),
            { status: 503 },
          ),
        expectedText: /Database unavailable/i,
      },
      {
        makeResponse: async () =>
          new Response(
            JSON.stringify({
              success: false,
              error: {
                code: "UPSTREAM_TIMEOUT",
                message: "The backend service timed out.",
                requestId: "req_504",
              },
            }),
            { status: 504 },
          ),
        expectedText: /Request timed out/i,
        expectedRequestId: "req_504",
        checkUnknown: true,
      },
      {
        makeResponse: async () => {
          throw new TypeError("Failed to fetch");
        },
        expectedText: /network error interrupted the request/i,
        checkUnknown: true,
      },
    ];

    let caseIdx = 0;
    let queryAttempts = 0;
    vi.stubGlobal(
      "fetch",
      makeBaseFetch(async () => {
        queryAttempts += 1;
        return cases[caseIdx]!.makeResponse();
      }),
    );

    renderWorkspace();
    const textarea = await screen.findByLabelText(/Natural-language question/i);
    fireEvent.change(textarea, { target: { value: "Check error handling" } });

    for (let i = 0; i < cases.length; i += 1) {
      caseIdx = i;
      const before = queryAttempts;
      if (i === 0 || !screen.queryByRole("button", { name: "Retry Query" })) {
        fireEvent.click(screen.getByRole("button", { name: /Run Query/i }));
      } else {
        fireEvent.click(screen.getByRole("button", { name: "Retry Query" }));
      }
      const item = cases[i]!;
      expect(await screen.findByText(item.expectedText)).toBeInTheDocument();
      // Confirm NO automatic retry happened
      expect(queryAttempts).toBe(before + 1);
      if (item.expectedRequestId) {
        expect(
          screen.getByText(`Reference ID: ${item.expectedRequestId}`),
        ).toBeInTheDocument();
      }
      if (item.checkUnknown) {
        expect(
          screen.getByText(/The request outcome is unknown/i),
        ).toBeInTheDocument();
      }
      if (item.checkRetryAfter) {
        expect(
          screen.getByText(/Suggested wait before retrying: 12 seconds/i),
        ).toBeInTheDocument();
      }
      if (i === 4) {
        expect(
          screen.getByText("Only SELECT statements are allowed."),
        ).toBeInTheDocument();
        expect(screen.getByText("DISALLOWED_STATEMENT")).toBeInTheDocument();
      }
    }

    // Finally verify 401 session expiry clears state without keeping an error alert
    vi.stubGlobal(
      "fetch",
      makeBaseFetch(
        async () =>
          new Response(
            JSON.stringify({
              success: false,
              error: { code: "UNAUTHORIZED", message: "Unauthorized" },
            }),
            { status: 401 },
          ),
      ),
    );
    fireEvent.click(screen.getByRole("button", { name: /Run Query/i }));
    await waitFor(() => {
      expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    });
  });
});
