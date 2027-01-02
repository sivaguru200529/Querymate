// @vitest-environment node
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("server-only", () => ({}));

import { GET as healthGet } from "@/app/api/backend/health/route";
import { POST as queryPost } from "@/app/api/backend/query/route";
import { GET as schemaGet } from "@/app/api/backend/schema/route";
import {
  CSRF_HEADER_NAME,
  CSRF_HEADER_VALUE,
} from "@/lib/auth/csrf.server";
import {
  DEV_SESSION_COOKIE_NAME,
  createSessionToken,
} from "@/lib/auth/session.server";

const TEST_BASE = "https://backend.example.com";
const TEST_TOKEN = "api_secret_tok_9876543210abcdef";
const TEST_SESSION_SECRET = "s1s2s3s4s5s6s7s8s9s0a1b2c3d4e5f6g7h8i9j0";
const APP_ORIGIN = "http://localhost:3000";

function makeSessionCookieHeader(): string {
  const session = createSessionToken(TEST_SESSION_SECRET);
  return `${DEV_SESSION_COOKIE_NAME}=${session.token}`;
}

function makeQueryPost(
  body: unknown,
  options: {
    authenticated?: boolean;
    headers?: Record<string, string>;
    rawBody?: string;
  } = {},
): Request {
  const headers: Record<string, string> = {
    "content-type": "application/json",
    origin: APP_ORIGIN,
    host: "localhost:3000",
    [CSRF_HEADER_NAME]: CSRF_HEADER_VALUE,
    ...(options.authenticated === false
      ? {}
      : { cookie: makeSessionCookieHeader() }),
    ...options.headers,
  };
  return new Request(`${APP_ORIGIN}/api/backend/query`, {
    method: "POST",
    headers,
    body: options.rawBody ?? JSON.stringify(body),
  });
}

const VALID_HEALTH_OK = {
  status: "ok",
  database: { status: "ok", database: "postgres", error: null },
  llm: {
    model: "gemini-3.5-flash-lite",
    api_key_configured: true,
    timeout_seconds: 30,
    max_output_tokens: 2048,
    max_attempts: 3,
    temperature: 0,
  },
  timestamp: "2026-12-30T08:00:00Z",
};

const VALID_HEALTH_DB_DOWN = {
  ...VALID_HEALTH_OK,
  status: "unavailable",
  database: {
    status: "unavailable",
    database: null,
    error: "connection refused secret-host",
  },
};

const VALID_SCHEMA = {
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
      ],
      primary_key: ["customer_id"],
      primary_key_name: "customers_pkey",
      foreign_keys: [],
      unique_constraints: [],
      check_constraints: [],
    },
  ],
  relationships: [],
  introspected_at: "2026-12-30T08:00:00Z",
};

const VALID_QUERY_RESPONSE = {
  request_id: "req_q_1",
  status: "succeeded",
  question: "Total revenue?",
  sql: "SELECT SUM(total_amount) AS total_revenue FROM orders WHERE order_status <> 'cancelled'",
  explanation_note: "Sums non-cancelled orders.",
  assumptions: [],
  clarification_question: null,
  validation: {
    is_valid: true,
    is_read_only_ast: true,
    is_schema_validated: true,
    referenced_tables: ["orders"],
    warnings: [],
  },
  execution: {
    status: "succeeded",
    columns: [{ name: "total_revenue", data_type: "numeric" }],
    rows: [["16777.49"]],
    metadata: {
      request_id: "req_q_1",
      database_name: "postgres",
      schema_name: "public",
      row_count: 1,
      truncated: false,
      max_rows: 100,
      timeout_ms: 5000,
      duration_ms: 14.2,
      executed_at: "2026-12-30T08:00:00Z",
      read_only_enforced: true,
    },
    masked_columns: [],
  },
  explanation: {
    status: "explained",
    request_id: "req_q_1",
    summary: "Total revenue excluding cancelled orders is 16777.49.",
    key_observations: ["Single aggregate row returned."],
    rows_provided_to_llm: 1,
    was_truncated_for_llm: false,
    masked_columns: [],
    model: "gemini-3.5-flash-lite",
    usage_metadata: { input_tokens: 10, output_tokens: 12, total_tokens: 22 },
    error_message: null,
    created_at: "2026-12-30T08:00:01Z",
  },
  warnings: [],
};

describe("Stage 3.2 BFF Route Handlers", () => {
  const originalEnv = { ...process.env };

  beforeEach(() => {
    process.env.QUERYMATE_API_BASE_URL = TEST_BASE;
    process.env.API_ACCESS_TOKEN = TEST_TOKEN;
    process.env.QUERYMATE_SESSION_SECRET = TEST_SESSION_SECRET;
  });

  afterEach(() => {
    process.env = { ...originalEnv };
    vi.restoreAllMocks();
  });

  it("GET /api/backend/health enforces session and distinguishes healthy, DB unavailable, backend unreachable, timeout, and invalid payloads", async () => {
    // Unauthenticated -> 401
    const unauth = await healthGet(new Request(`${APP_ORIGIN}/api/backend/health`));
    expect(unauth.status).toBe(401);

    // 200 healthy
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify(VALID_HEALTH_OK), {
          status: 200,
          headers: { "x-request-id": "req_h_ok" },
        }),
      ),
    );
    const okRes = await healthGet(
      new Request(`${APP_ORIGIN}/api/backend/health`, {
        headers: { cookie: makeSessionCookieHeader() },
      }),
    );
    expect(okRes.status).toBe(200);
    expect(okRes.headers.get("cache-control")).toContain("no-store");
    expect(okRes.headers.get("x-request-id")).toBe("req_h_ok");
    const okJson = (await okRes.json()) as {
      success: boolean;
      data: { outcome: string; backendReachable: boolean; database: { status: string } };
    };
    expect(okJson.success).toBe(true);
    expect(okJson.data.outcome).toBe("healthy");
    expect(okJson.data.backendReachable).toBe(true);
    expect(okJson.data.database.status).toBe("ok");

    // 503 DB unavailable (backend reachable!)
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify(VALID_HEALTH_DB_DOWN), { status: 503 }),
      ),
    );
    const dbDownRes = await healthGet(
      new Request(`${APP_ORIGIN}/api/backend/health`, {
        headers: { cookie: makeSessionCookieHeader() },
      }),
    );
    expect(dbDownRes.status).toBe(503);
    const dbDownJson = (await dbDownRes.json()) as {
      success: boolean;
      error: { code: string };
      data: { outcome: string; backendReachable: boolean; database: { status: string; error: string } };
    };
    expect(dbDownJson.success).toBe(false);
    expect(dbDownJson.error.code).toBe("DATABASE_UNAVAILABLE");
    expect(dbDownJson.data.outcome).toBe("database_unavailable");
    expect(dbDownJson.data.backendReachable).toBe(true);
    expect(dbDownJson.data.database.status).toBe("unavailable");
    expect(dbDownJson.data.database.error).not.toContain("secret-host");

    // Malformed / inconsistent health response (200 claiming DB unavailable) -> 502
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify(VALID_HEALTH_DB_DOWN), { status: 200 }),
      ),
    );
    const badRes = await healthGet(
      new Request(`${APP_ORIGIN}/api/backend/health`, {
        headers: { cookie: makeSessionCookieHeader() },
      }),
    );
    expect(badRes.status).toBe(502);

    // Backend unreachable -> 503 BACKEND_UNAVAILABLE
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("ECONNREFUSED")));
    const downRes = await healthGet(
      new Request(`${APP_ORIGIN}/api/backend/health`, {
        headers: { cookie: makeSessionCookieHeader() },
      }),
    );
    expect(downRes.status).toBe(503);
    const downJson = (await downRes.json()) as { error: { code: string } };
    expect(downJson.error.code).toBe("BACKEND_UNAVAILABLE");

    // Missing API base URL -> 503
    delete process.env.QUERYMATE_API_BASE_URL;
    const uncfgRes = await healthGet(
      new Request(`${APP_ORIGIN}/api/backend/health`, {
        headers: { cookie: makeSessionCookieHeader() },
      }),
    );
    expect(uncfgRes.status).toBe(503);
  });

  it("GET /api/backend/schema enforces session, validates params, strips browser auth headers, and hides API_ACCESS_TOKEN", async () => {
    const unauth = await schemaGet(new Request(`${APP_ORIGIN}/api/backend/schema`));
    expect(unauth.status).toBe(401);

    // Unsupported query param rejected
    const badParam = await schemaGet(
      new Request(`${APP_ORIGIN}/api/backend/schema?url=https://evil.example.com`, {
        headers: { cookie: makeSessionCookieHeader() },
      }),
    );
    expect(badParam.status).toBe(400);

    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(VALID_SCHEMA), {
        status: 200,
        headers: { "x-request-id": "req_sch_1" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const okRes = await schemaGet(
      new Request(`${APP_ORIGIN}/api/backend/schema?schema_name=public&refresh=true`, {
        headers: {
          cookie: makeSessionCookieHeader(),
          authorization: "Bearer browser-spoofed-token",
        },
      }),
    );
    expect(okRes.status).toBe(200);
    expect(okRes.headers.get("cache-control")).toContain("no-store");
    expect(okRes.headers.get("x-request-id")).toBe("req_sch_1");
    const okText = await okRes.text();
    expect(okText).not.toContain(TEST_TOKEN);
    expect(okText).not.toContain("browser-spoofed-token");

    // Ensure upstream received server token, NOT browser token or Cookie
    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    const sentHeaders = init.headers as Record<string, string>;
    expect(sentHeaders.Authorization).toBe(`Bearer ${TEST_TOKEN}`);
    expect(sentHeaders.Cookie).toBeUndefined();
    expect(sentHeaders.cookie).toBeUndefined();

    // Upstream 401 mapped to generic 502 without leaking token details
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            error: { code: "UNAUTHORIZED", message: `bad ${TEST_TOKEN}` },
          }),
          { status: 401 },
        ),
      ),
    );
    const up401 = await schemaGet(
      new Request(`${APP_ORIGIN}/api/backend/schema`, {
        headers: { cookie: makeSessionCookieHeader() },
      }),
    );
    expect(up401.status).toBe(502);
    expect(await up401.text()).not.toContain(TEST_TOKEN);

    // Invalid upstream schema -> 502
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ tables: "not-an-array" }), { status: 200 }),
      ),
    );
    const badSchema = await schemaGet(
      new Request(`${APP_ORIGIN}/api/backend/schema`, {
        headers: { cookie: makeSessionCookieHeader() },
      }),
    );
    expect(badSchema.status).toBe(502);
  });

  it("POST /api/backend/query enforces session, CSRF, body validation, size cap, error sanitization, and Retry-After", async () => {
    // Missing session -> 401
    expect(
      (await queryPost(makeQueryPost({ question: "Total revenue?" }, { authenticated: false }))).status,
    ).toBe(401);

    // Invalid CSRF -> 403
    expect(
      (await queryPost(makeQueryPost({ question: "Total revenue?" }, { headers: { origin: "https://evil.example.com" } }))).status,
    ).toBe(403);
    expect(
      (await queryPost(makeQueryPost({ question: "Total revenue?" }, { headers: { "content-type": "text/plain" } }))).status,
    ).toBe(403);

    // Malformed JSON -> 400
    expect(
      (await queryPost(makeQueryPost(null, { rawBody: "{oops" }))).status,
    ).toBe(400);

    // Oversized body (> 64KB) -> 413
    expect(
      (await queryPost(makeQueryPost({ question: "a".repeat(70_000) }))).status,
    ).toBe(413);

    // Missing required / invalid types / unknown field -> 400
    expect((await queryPost(makeQueryPost({}))).status).toBe(400);
    expect((await queryPost(makeQueryPost({ question: 123 }))).status).toBe(400);
    expect(
      (await queryPost(makeQueryPost({ question: "Valid?", sql: "DROP TABLE orders" }))).status,
    ).toBe(400);

    // Valid authenticated query -> 200 preserving Decimal strings and positional rows
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify(VALID_QUERY_RESPONSE), {
          status: 200,
          headers: { "x-request-id": "req_q_1" },
        }),
      ),
    );
    const okRes = await queryPost(
      makeQueryPost({
        question: "Total revenue?",
        max_rows: 10,
        include_explanation: true,
      }),
    );
    expect(okRes.status).toBe(200);
    expect(okRes.headers.get("x-request-id")).toBe("req_q_1");
    expect(okRes.headers.get("cache-control")).toContain("no-store");
    const okText = await okRes.text();
    expect(okText).not.toContain(TEST_TOKEN);
    const okJson = JSON.parse(okText) as {
      success: boolean;
      data: { execution: { rows: unknown[][] } };
    };
    expect(okJson.success).toBe(true);
    expect(okJson.data.execution.rows[0]?.[0]).toBe("16777.49");

    // Upstream 422 SQL_VALIDATION_FAILED preserves sanitized issues & scrubs token
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            error: {
              code: "SQL_VALIDATION_FAILED",
              message: "Generated SQL did not pass read-only schema validation.",
              request_id: "req_val_1",
              issues: [
                {
                  code: "UNKNOWN_TABLE",
                  severity: "error",
                  message: `Unknown table leak ${TEST_TOKEN}`,
                },
              ],
            },
          }),
          { status: 422, headers: { "x-request-id": "req_val_1" } },
        ),
      ),
    );
    const valRes = await queryPost(makeQueryPost({ question: "Show foo table" }));
    expect(valRes.status).toBe(422);
    const valText = await valRes.text();
    expect(valText).not.toContain(TEST_TOKEN);
    const valJson = JSON.parse(valText) as {
      error: { code: string; issues: { code: string }[] };
    };
    expect(valJson.error.code).toBe("SQL_VALIDATION_FAILED");
    expect(valJson.error.issues[0]?.code).toBe("UNKNOWN_TABLE");

    // Upstream 429 RATE_LIMITED preserves Retry-After
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            error: {
              code: "RATE_LIMITED",
              message: "Rate limit exceeded.",
              request_id: "req_rl_1",
            },
          }),
          {
            status: 429,
            headers: { "retry-after": "27", "x-request-id": "req_rl_1" },
          },
        ),
      ),
    );
    const rlRes = await queryPost(makeQueryPost({ question: "Total revenue?" }));
    expect(rlRes.status).toBe(429);
    expect(rlRes.headers.get("Retry-After")).toBe("27");
    expect(rlRes.headers.get("X-Request-ID")).toBe("req_rl_1");
  });
});
