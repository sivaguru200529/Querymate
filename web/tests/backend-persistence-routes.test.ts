// @vitest-environment node
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("server-only", () => ({}));

import {
  DELETE as historyBulkDelete,
  GET as historyListGet,
} from "@/app/api/backend/history/route";
import {
  DELETE as historyItemDelete,
  GET as historyItemGet,
} from "@/app/api/backend/history/[id]/route";
import {
  GET as savedListGet,
  POST as savedCreatePost,
} from "@/app/api/backend/saved-queries/route";
import {
  DELETE as savedItemDelete,
  GET as savedItemGet,
  PATCH as savedItemPatch,
} from "@/app/api/backend/saved-queries/[id]/route";
import {
  CSRF_HEADER_NAME,
  CSRF_HEADER_VALUE,
} from "@/lib/auth/csrf.server";
import {
  DEV_SESSION_COOKIE_NAME,
  SESSION_TTL_SECONDS,
  createSessionToken,
} from "@/lib/auth/session.server";

const TEST_BASE = "https://backend.example.com";
const TEST_TOKEN = "api_secret_tok_9876543210abcdef";
const TEST_SESSION_SECRET = "s1s2s3s4s5s6s7s8s9s0a1b2c3d4e5f6g7h8i9j0";
const APP_ORIGIN = "http://localhost:3000";
const SAMPLE_UUID = "11111111-2222-4333-8444-555555555555";

function makeSessionCookie(nowMs: number = Date.now()): string {
  const session = createSessionToken(TEST_SESSION_SECRET, nowMs);
  return `${DEV_SESSION_COOKIE_NAME}=${session.token}`;
}

function makeReq(
  path: string,
  options: {
    method?: "GET" | "POST" | "PATCH" | "DELETE";
    cookie?: string | null;
    csrf?: boolean;
    origin?: string | null;
    body?: unknown;
    requestId?: string;
  } = {},
): Request {
  const method = options.method ?? "GET";
  const headers: Record<string, string> = {
    host: "localhost:3000",
  };
  if (options.cookie !== null) {
    headers.cookie = options.cookie ?? makeSessionCookie();
  }
  if (options.requestId) {
    headers["x-request-id"] = options.requestId;
  }
  if (method !== "GET") {
    headers["content-type"] = "application/json";
    if (options.csrf !== false) {
      headers[CSRF_HEADER_NAME] = CSRF_HEADER_VALUE;
    }
    if (options.origin !== null) {
      headers.origin = options.origin ?? APP_ORIGIN;
    }
  }
  return new Request(`${APP_ORIGIN}${path}`, {
    method,
    headers,
    body:
      method === "POST" || method === "PATCH"
        ? JSON.stringify(options.body ?? {})
        : method === "DELETE"
          ? JSON.stringify({})
          : undefined,
  });
}

const SAMPLE_HISTORY_ITEM = {
  id: SAMPLE_UUID,
  request_id: "req_h1",
  question: "Show 100% revenue_share",
  business_context: null,
  schema_name: "public",
  query_settings: { max_rows: 10 },
  database_name: "querymate_db",
  generated_sql: "SELECT 1",
  status: "succeeded",
  error_code: null,
  row_count: 1,
  truncated: false,
  execution_duration_ms: 12,
  referenced_tables: ["customers"],
  masked_columns: ["email"],
  warnings: [],
  created_at: "2026-12-30T10:00:00Z",
};

const SAMPLE_SAVED_ITEM = {
  id: SAMPLE_UUID,
  name: "Top Customers",
  description: "Revenue leaderboard",
  question: "Show top 5 customers",
  business_context: "Exclude cancelled",
  schema_name: "public",
  max_rows: 5,
  timeout_ms: 4000,
  include_explanation: true,
  force_schema_refresh: false,
  additional_masked_columns: [],
  version: 1,
  created_at: "2026-12-30T10:00:00Z",
  updated_at: "2026-12-30T10:00:00Z",
};

describe("Stage 3.5.3 Persistence BFF Routes", () => {
  beforeEach(() => {
    vi.stubEnv("QUERYMATE_API_BASE_URL", TEST_BASE);
    vi.stubEnv("API_ACCESS_TOKEN", TEST_TOKEN);
    vi.stubEnv("QUERYMATE_SESSION_SECRET", TEST_SESSION_SECRET);
    vi.stubEnv("QUERYMATE_DEMO_PASSCODE", "demo-passcode-1234");
  });

  afterEach(() => {
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
  });

  it("enforces session auth (missing, invalid, expired) and CSRF on all 9 endpoints", async () => {
    const fetchSpy = vi.fn();
    vi.stubGlobal("fetch", fetchSpy);

    const expiredCookie = makeSessionCookie(
      Date.now() - (SESSION_TTL_SECONDS + 120) * 1000,
    );
    const badCookies = [null, `${DEV_SESSION_COOKIE_NAME}=invalid.token`, expiredCookie];
    const ctx = { params: Promise.resolve({ id: SAMPLE_UUID }) };

    for (const cookie of badCookies) {
      expect((await historyListGet(makeReq("/api/backend/history", { cookie }))).status).toBe(401);
      expect(
        (await historyBulkDelete(makeReq("/api/backend/history?confirm=true", { method: "DELETE", cookie }))).status,
      ).toBe(401);
      expect((await historyItemGet(makeReq(`/api/backend/history/${SAMPLE_UUID}`, { cookie }), ctx)).status).toBe(401);
      expect(
        (await historyItemDelete(makeReq(`/api/backend/history/${SAMPLE_UUID}`, { method: "DELETE", cookie }), ctx)).status,
      ).toBe(401);
      expect((await savedListGet(makeReq("/api/backend/saved-queries", { cookie }))).status).toBe(401);
      expect(
        (await savedCreatePost(makeReq("/api/backend/saved-queries", { method: "POST", cookie, body: { name: "A", question: "Show rows" } }))).status,
      ).toBe(401);
      expect((await savedItemGet(makeReq(`/api/backend/saved-queries/${SAMPLE_UUID}`, { cookie }), ctx)).status).toBe(401);
      expect(
        (await savedItemPatch(makeReq(`/api/backend/saved-queries/${SAMPLE_UUID}`, { method: "PATCH", cookie, body: { expected_version: 1, name: "B" } }), ctx)).status,
      ).toBe(401);
      expect(
        (await savedItemDelete(makeReq(`/api/backend/saved-queries/${SAMPLE_UUID}`, { method: "DELETE", cookie }), ctx)).status,
      ).toBe(401);
    }

    // CSRF checks on every mutating route (missing header, missing origin, wrong origin)
    for (const badOpts of [
      { csrf: false },
      { origin: null },
      { origin: "https://evil.example.com" },
    ]) {
      expect(
        (await historyBulkDelete(makeReq("/api/backend/history?confirm=true", { method: "DELETE", ...badOpts }))).status,
      ).toBe(403);
      expect(
        (await historyItemDelete(makeReq(`/api/backend/history/${SAMPLE_UUID}`, { method: "DELETE", ...badOpts }), ctx)).status,
      ).toBe(403);
      expect(
        (await savedCreatePost(makeReq("/api/backend/saved-queries", { method: "POST", body: { name: "A", question: "Show rows" }, ...badOpts }))).status,
      ).toBe(403);
      expect(
        (await savedItemPatch(makeReq(`/api/backend/saved-queries/${SAMPLE_UUID}`, { method: "PATCH", body: { expected_version: 1, name: "B" }, ...badOpts }), ctx)).status,
      ).toBe(403);
      expect(
        (await savedItemDelete(makeReq(`/api/backend/saved-queries/${SAMPLE_UUID}`, { method: "DELETE", ...badOpts }), ctx)).status,
      ).toBe(403);
    }

    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("validates and forwards query history list, get, delete, and bulk delete routes", async () => {
    const fetchCalls: Array<{ url: string; init: RequestInit }> = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        fetchCalls.push({ url, init: init ?? {} });
        const method = init?.method ?? "GET";
        if (method === "GET" && url.includes(`/api/v1/query-history/${SAMPLE_UUID}`)) {
          return new Response(JSON.stringify(SAMPLE_HISTORY_ITEM), {
            status: 200,
            headers: { "X-Request-ID": "req_up_hget" },
          });
        }
        if (method === "GET" && url.includes("/api/v1/query-history?")) {
          return new Response(
            JSON.stringify({
              items: [SAMPLE_HISTORY_ITEM],
              next_cursor: "abc123",
              has_more: true,
              limit: 10,
            }),
            { status: 200, headers: { "X-Request-ID": "req_up_hlist" } },
          );
        }
        if (method === "DELETE" && url.includes(`/api/v1/query-history/${SAMPLE_UUID}`)) {
          return new Response(JSON.stringify({ deleted: true, id: SAMPLE_UUID }), {
            status: 200,
          });
        }
        if (method === "DELETE" && url.includes("confirm=true")) {
          return new Response(JSON.stringify({ deleted_count: 3 }), { status: 200 });
        }
        return new Response("{}", { status: 404 });
      }),
    );

    // Reject invalid params & owner_id & invalid UUID / path traversal
    expect((await historyListGet(makeReq("/api/backend/history?limit=101"))).status).toBe(422);
    expect((await historyListGet(makeReq("/api/backend/history?limit=0"))).status).toBe(422);
    expect((await historyListGet(makeReq("/api/backend/history?cursor=bad!cursor"))).status).toBe(422);
    expect((await historyListGet(makeReq("/api/backend/history?status=bogus"))).status).toBe(422);
    expect((await historyListGet(makeReq("/api/backend/history?owner_id=other"))).status).toBe(422);
    expect((await historyBulkDelete(makeReq("/api/backend/history", { method: "DELETE" }))).status).toBe(422);
    expect((await historyBulkDelete(makeReq("/api/backend/history?confirm=false", { method: "DELETE" }))).status).toBe(422);
    expect(
      (await historyItemGet(makeReq("/api/backend/history/not-a-uuid"), { params: Promise.resolve({ id: "../health" }) })).status,
    ).toBe(422);
    expect(
      (await historyItemDelete(makeReq("/api/backend/history/not-a-uuid", { method: "DELETE" }), { params: Promise.resolve({ id: "bad" }) })).status,
    ).toBe(422);
    expect(fetchCalls).toHaveLength(0);

    // Valid list with URL encoding preserved
    const listRes = await historyListGet(
      makeReq("/api/backend/history?limit=10&cursor=eyJ0IjoiMSJ9&status=succeeded&search=100%25%20rev", {
        requestId: "cli_req_1",
      }),
    );
    expect(listRes.status).toBe(200);
    expect(listRes.headers.get("cache-control")).toContain("no-store");
    expect(listRes.headers.get("x-request-id")).toBe("req_up_hlist");
    const listBody = await listRes.json();
    expect(listBody.data.items).toHaveLength(1);
    expect(listBody.data.items[0]).not.toHaveProperty("generated_sql");
    expect(listBody.data.items[0]).not.toHaveProperty("sql");
    const sentListUrl = new URL(fetchCalls[0]!.url);
    expect(sentListUrl.origin).toBe(TEST_BASE);
    expect(sentListUrl.pathname).toBe("/api/v1/query-history");
    expect(sentListUrl.searchParams.get("search")).toBe("100% rev");
    expect((fetchCalls[0]!.init.headers as Record<string, string>).Authorization).toBe(`Bearer ${TEST_TOKEN}`);
    expect((fetchCalls[0]!.init.headers as Record<string, string>).Cookie).toBeUndefined();

    const ctx = { params: Promise.resolve({ id: SAMPLE_UUID }) };
    const detailRes = await historyItemGet(makeReq(`/api/backend/history/${SAMPLE_UUID}`), ctx);
    expect(detailRes.status).toBe(200);
    expect((await detailRes.json()).data.generated_sql).toBe("SELECT 1");
    expect(
      (await historyItemDelete(makeReq(`/api/backend/history/${SAMPLE_UUID}`, { method: "DELETE" }), ctx)).status,
    ).toBe(200);
    const bulkRes = await historyBulkDelete(
      makeReq("/api/backend/history?confirm=true", { method: "DELETE" }),
    );
    expect(bulkRes.status).toBe(200);
    expect(await bulkRes.json()).toEqual({ success: true, data: { deleted_count: 3 } });
  });

  it("validates and forwards saved-query CRUD routes and rejects owner_id/SQL/extra keys", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = init?.method ?? "GET";
        if (method === "GET" && url.includes(`/api/v1/saved-queries/${SAMPLE_UUID}`)) {
          return new Response(JSON.stringify(SAMPLE_SAVED_ITEM), { status: 200 });
        }
        if (method === "GET") {
          return new Response(
            JSON.stringify({
              items: [SAMPLE_SAVED_ITEM],
              next_cursor: null,
              has_more: false,
              limit: 20,
            }),
            { status: 200 },
          );
        }
        if (method === "POST") {
          return new Response(JSON.stringify(SAMPLE_SAVED_ITEM), { status: 201 });
        }
        if (method === "PATCH") {
          return new Response(
            JSON.stringify({ ...SAMPLE_SAVED_ITEM, name: "Renamed", version: 2 }),
            { status: 200 },
          );
        }
        if (method === "DELETE") {
          return new Response(JSON.stringify({ deleted: true, id: SAMPLE_UUID }), {
            status: 200,
          });
        }
        return new Response("{}", { status: 404 });
      }),
    );

    const ctx = { params: Promise.resolve({ id: SAMPLE_UUID }) };

    // Strict POST validation rejections
    for (const badBody of [
      { name: "A", question: "Show rows", owner_id: "other" },
      { name: "A", question: "Show rows", generated_sql: "SELECT 1" },
      { name: "A", question: "Show rows", sql: "SELECT 1" },
      { name: "A", question: "Show rows", extra: true },
      { name: "", question: "Show rows" },
      { name: "A", question: "hi" },
      { name: "A", question: "Show rows", max_rows: 1001 },
    ]) {
      expect(
        (await savedCreatePost(makeReq("/api/backend/saved-queries", { method: "POST", body: badBody }))).status,
      ).toBe(422);
    }

    // Strict PATCH validation rejections
    for (const badPatch of [
      { name: "Missing version" },
      { expected_version: 0, name: "Bad version" },
      { expected_version: 1, owner_id: "other" },
      { expected_version: 1, generated_sql: "SELECT 1" },
      { expected_version: 1, sql: "SELECT 1" },
      { expected_version: 1, unexpected: 1 },
    ]) {
      expect(
        (await savedItemPatch(makeReq(`/api/backend/saved-queries/${SAMPLE_UUID}`, { method: "PATCH", body: badPatch }), ctx)).status,
      ).toBe(422);
    }

    expect((await savedListGet(makeReq("/api/backend/saved-queries?limit=20&search=top"))).status).toBe(200);
    const createdRes = await savedCreatePost(
      makeReq("/api/backend/saved-queries", {
        method: "POST",
        body: {
          name: "Top Customers",
          description: "Revenue leaderboard",
          question: "Show top 5 customers",
          business_context: "Exclude cancelled",
          schema_name: "public",
          max_rows: 5,
          timeout_ms: 4000,
          include_explanation: true,
        },
      }),
    );
    expect(createdRes.status).toBe(201);
    expect((await createdRes.json()).data.id).toBe(SAMPLE_UUID);

    expect((await savedItemGet(makeReq(`/api/backend/saved-queries/${SAMPLE_UUID}`), ctx)).status).toBe(200);

    const patchedRes = await savedItemPatch(
      makeReq(`/api/backend/saved-queries/${SAMPLE_UUID}`, {
        method: "PATCH",
        body: { expected_version: 1, name: "Renamed" },
      }),
      ctx,
    );
    expect(patchedRes.status).toBe(200);
    expect((await patchedRes.json()).data.version).toBe(2);

    expect(
      (await savedItemDelete(makeReq(`/api/backend/saved-queries/${SAMPLE_UUID}`, { method: "DELETE" }), ctx)).status,
    ).toBe(200);
  });

  it("maps backend 404, 409, 422, 503, timeout, connection failure, and malformed JSON safely without leaks", async () => {
    const ctx = { params: Promise.resolve({ id: SAMPLE_UUID }) };
    const failureCases = [
      {
        mock: async () =>
          new Response(
            JSON.stringify({
              error: { code: "NOT_FOUND", message: `leak ${TEST_TOKEN}`, request_id: "r404" },
            }),
            { status: 404 },
          ),
        expectedStatus: 404,
        expectedCode: "NOT_FOUND",
      },
      {
        mock: async () =>
          new Response(
            JSON.stringify({
              error: { code: "CONFLICT", message: "Duplicate name", request_id: "r409" },
            }),
            { status: 409 },
          ),
        expectedStatus: 409,
        expectedCode: "CONFLICT",
      },
      {
        mock: async () =>
          new Response(
            JSON.stringify({
              error: { code: "INVALID_REQUEST", message: "Bad field", request_id: "r422" },
            }),
            { status: 422 },
          ),
        expectedStatus: 422,
        expectedCode: "INVALID_REQUEST",
      },
      {
        mock: async () =>
          new Response(
            JSON.stringify({
              error: {
                code: "METADATA_DB_UNAVAILABLE",
                message: `postgres://secret@${TEST_BASE}`,
                request_id: "r503",
              },
            }),
            { status: 503 },
          ),
        expectedStatus: 503,
        expectedCode: "METADATA_DB_UNAVAILABLE",
      },
      {
        mock: async () => {
          const err = new Error("timed out");
          err.name = "TimeoutError";
          throw err;
        },
        expectedStatus: 504,
        expectedCode: "UPSTREAM_TIMEOUT",
      },
      {
        mock: async () => {
          throw new TypeError(`ECONNREFUSED ${TEST_BASE}`);
        },
        expectedStatus: 503,
        expectedCode: "BACKEND_UNAVAILABLE",
      },
      {
        mock: async () => new Response("not-json", { status: 200 }),
        expectedStatus: 502,
        expectedCode: "INVALID_UPSTREAM_RESPONSE",
      },
    ];

    for (const item of failureCases) {
      vi.stubGlobal("fetch", vi.fn(item.mock));
      const res = await savedItemGet(makeReq(`/api/backend/saved-queries/${SAMPLE_UUID}`), ctx);
      const rawText = await res.text();
      expect(res.status).toBe(item.expectedStatus);
      const json = JSON.parse(rawText);
      expect(json.success).toBe(false);
      expect(json.error.code).toBe(item.expectedCode);
      expect(rawText).not.toContain(TEST_TOKEN);
      expect(rawText).not.toContain(TEST_BASE);
      expect(rawText).not.toContain("postgres://");
    }
  });
});
