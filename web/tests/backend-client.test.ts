// @vitest-environment node
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("server-only", () => ({}));

import { callBackendEndpoint } from "@/lib/backend/client.server";

const TEST_BASE = "https://backend.example.com";
const TEST_TOKEN = "api_secret_tok_9876543210abcdef";

describe("Stage 3.2 Backend Client (server-only)", () => {
  const originalEnv = { ...process.env };

  beforeEach(() => {
    process.env.QUERYMATE_API_BASE_URL = TEST_BASE;
    process.env.API_ACCESS_TOKEN = TEST_TOKEN;
  });

  afterEach(() => {
    process.env = { ...originalEnv };
    vi.restoreAllMocks();
  });

  it("constructs fixed upstream URL, attaches Bearer token when required, disables redirects/cache, and preserves X-Request-ID", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: {
          "content-type": "application/json",
          "x-request-id": "req_upstream_123",
        },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const result = await callBackendEndpoint({
      endpoint: "schema",
      method: "GET",
      requireAuth: true,
      timeoutMs: 5000,
      requestId: "req_client_1",
      queryParams: { schema_name: "public", refresh: "true" },
    });

    expect(result.ok).toBe(true);
    if (result.ok) {
      expect(result.status).toBe(200);
      expect(result.requestId).toBe("req_upstream_123");
    }

    const [calledUrl, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(calledUrl).toBe(
      `${TEST_BASE}/api/v1/schema?schema_name=public&refresh=true`,
    );
    expect(init.redirect).toBe("error");
    expect(init.cache).toBe("no-store");
    expect(init.headers).toMatchObject({
      Accept: "application/json",
      Authorization: `Bearer ${TEST_TOKEN}`,
      "X-Request-ID": "req_client_1",
    });
  });

  it("omits Authorization header cleanly when API_ACCESS_TOKEN is unset or requireAuth is false", async () => {
    delete process.env.API_ACCESS_TOKEN;
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ status: "ok" }), { status: 200 }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await callBackendEndpoint({
      endpoint: "health",
      method: "GET",
      requireAuth: false,
      timeoutMs: 5000,
    });

    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect((init.headers as Record<string, string>).Authorization).toBeUndefined();
  });

  it("fails safely with 503 when QUERYMATE_API_BASE_URL is missing", async () => {
    delete process.env.QUERYMATE_API_BASE_URL;
    const res = await callBackendEndpoint({
      endpoint: "health",
      method: "GET",
      requireAuth: false,
      timeoutMs: 5000,
    });
    expect(res.ok).toBe(false);
    if (!res.ok) {
      expect(res.status).toBe(503);
      expect(res.code).toBe("BACKEND_UNAVAILABLE");
    }
  });

  it("maps timeout, connection failure, redirect responses, and invalid JSON safely without leaking tokens", async () => {
    // Timeout
    const timeoutErr = new DOMException("aborted", "TimeoutError");
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(timeoutErr));
    const timeoutRes = await callBackendEndpoint({
      endpoint: "query",
      method: "POST",
      requireAuth: true,
      timeoutMs: 100,
      jsonBody: { question: "test question" },
    });
    expect(timeoutRes.ok).toBe(false);
    if (!timeoutRes.ok) {
      expect(timeoutRes.status).toBe(504);
      expect(timeoutRes.code).toBe("UPSTREAM_TIMEOUT");
      expect(JSON.stringify(timeoutRes)).not.toContain(TEST_TOKEN);
    }

    // Connection failure
    vi.stubGlobal(
      "fetch",
      vi.fn().mockRejectedValue(new TypeError(`fetch failed ${TEST_TOKEN}`)),
    );
    const connRes = await callBackendEndpoint({
      endpoint: "schema",
      method: "GET",
      requireAuth: true,
      timeoutMs: 5000,
    });
    expect(connRes.ok).toBe(false);
    if (!connRes.ok) {
      expect(connRes.status).toBe(503);
      expect(connRes.code).toBe("BACKEND_UNAVAILABLE");
      expect(JSON.stringify(connRes)).not.toContain(TEST_TOKEN);
    }

    // Redirect rejected
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(null, {
          status: 302,
          headers: { location: "https://evil.example.com" },
        }),
      ),
    );
    const redirRes = await callBackendEndpoint({
      endpoint: "schema",
      method: "GET",
      requireAuth: true,
      timeoutMs: 5000,
    });
    expect(redirRes.ok).toBe(false);
    if (!redirRes.ok) {
      expect(redirRes.status).toBe(502);
      expect(redirRes.code).toBe("INVALID_UPSTREAM_RESPONSE");
    }

    // Malformed non-JSON response
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(new Response("<html>bad</html>", { status: 200 })),
    );
    const badJsonRes = await callBackendEndpoint({
      endpoint: "schema",
      method: "GET",
      requireAuth: true,
      timeoutMs: 5000,
    });
    expect(badJsonRes.ok).toBe(false);
    if (!badJsonRes.ok) {
      expect(badJsonRes.status).toBe(502);
      expect(badJsonRes.code).toBe("INVALID_UPSTREAM_RESPONSE");
    }
  });
});
