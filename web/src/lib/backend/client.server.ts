import "server-only";

import { randomUUID } from "node:crypto";

import { getServerEnv } from "@/lib/env.server";

export const BACKEND_TIMEOUTS_MS = {
  health: 60_000, // Tolerates Render Free-tier cold starts (~41.8s observed in M13)
  schema: 30_000,
  query: 90_000,
  persistence: 15_000,
} as const;

const UPSTREAM_PATHS = {
  health: "/health",
  schema: "/api/v1/schema",
  query: "/api/v1/query",
  history: "/api/v1/query-history",
  savedQueries: "/api/v1/saved-queries",
} as const;

const SAFE_REQUEST_ID_RE = /^[A-Za-z0-9._-]{1,128}$/;
const SAFE_UUID_SUFFIX_RE =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export type UpstreamEndpointKey = keyof typeof UPSTREAM_PATHS;

export type UpstreamFetchResult =
  | {
      readonly ok: true;
      readonly status: number;
      readonly data: unknown;
      readonly requestId: string;
      readonly retryAfter: string | null;
      readonly secretsToScrub: readonly string[];
    }
  | {
      readonly ok: false;
      readonly status: 502 | 503 | 504;
      readonly code:
        | "BACKEND_UNAVAILABLE"
        | "UPSTREAM_TIMEOUT"
        | "INVALID_UPSTREAM_RESPONSE";
      readonly message: string;
      readonly requestId: string;
    };

function sanitizeRequestId(raw: string | null): string {
  if (raw) {
    const cleaned = raw.trim();
    if (SAFE_REQUEST_ID_RE.test(cleaned)) {
      return cleaned;
    }
  }
  return `bff_${randomUUID().replaceAll("-", "")}`;
}

function sanitizeRetryAfter(raw: string | null): string | null {
  if (!raw) {
    return null;
  }
  const cleaned = raw.trim();
  if (!/^\d+$/.test(cleaned)) {
    return null;
  }
  const seconds = Number(cleaned);
  if (!Number.isSafeInteger(seconds) || seconds <= 0 || seconds > 86_400) {
    return null;
  }
  return String(seconds);
}

function buildUpstreamUrl(
  baseUrl: string,
  endpoint: UpstreamEndpointKey,
  options: {
    readonly pathId?: string;
    readonly queryParams?: Record<string, string>;
  } = {},
): string {
  const basePath = UPSTREAM_PATHS[endpoint];
  let fullPath: string = basePath;
  if (options.pathId !== undefined) {
    if (!SAFE_UUID_SUFFIX_RE.test(options.pathId)) {
      throw new Error("Invalid upstream identifier format.");
    }
    fullPath = `${basePath}/${options.pathId}`;
  }
  const target = new URL(fullPath, `${baseUrl}/`);
  if (options.queryParams) {
    for (const [key, value] of Object.entries(options.queryParams)) {
      target.searchParams.set(key, value);
    }
  }
  return target.toString();
}

function isTimeoutError(error: unknown): boolean {
  if (!(error instanceof Error)) {
    return false;
  }
  return error.name === "TimeoutError" || error.name === "AbortError";
}

/**
 * Execute a single server-side fetch against an allowlisted FastAPI endpoint.
 *
 * Security guarantees:
 * - Upstream URL is constructed solely from validated env config + fixed path.
 * - Never forwards browser Authorization or Cookie headers.
 * - Attaches server-only API_ACCESS_TOKEN only when requireAuth is true.
 * - Disables redirects (redirect: "error") and caching (cache: "no-store").
 * - Never retries automatically and never logs tokens, bodies, or SQL.
 */
export async function callBackendEndpoint(options: {
  readonly endpoint: UpstreamEndpointKey;
  readonly method: "GET" | "POST" | "PATCH" | "DELETE";
  readonly requireAuth: boolean;
  readonly timeoutMs: number;
  readonly requestId?: string | null;
  readonly pathId?: string;
  readonly queryParams?: Record<string, string>;
  readonly jsonBody?: unknown;
}): Promise<UpstreamFetchResult> {
  const requestId = sanitizeRequestId(options.requestId ?? null);

  let env;
  try {
    env = getServerEnv();
  } catch {
    return {
      ok: false,
      status: 503,
      code: "BACKEND_UNAVAILABLE",
      message: "The backend service is temporarily unavailable.",
      requestId,
    };
  }

  const secretsToScrub: string[] = [];
  if (env.apiAccessToken) {
    secretsToScrub.push(env.apiAccessToken);
  }
  if (env.apiBaseUrl) {
    secretsToScrub.push(env.apiBaseUrl);
  }

  const headers: Record<string, string> = {
    Accept: "application/json",
    "X-Request-ID": requestId,
  };

  if (options.requireAuth && env.apiAccessToken) {
    headers.Authorization = `Bearer ${env.apiAccessToken}`;
  }

  if (options.method === "POST" || options.method === "PATCH") {
    headers["Content-Type"] = "application/json";
  }

  let url: string;
  try {
    url = buildUpstreamUrl(env.apiBaseUrl, options.endpoint, {
      pathId: options.pathId,
      queryParams: options.queryParams,
    });
  } catch {
    return {
      ok: false,
      status: 502,
      code: "INVALID_UPSTREAM_RESPONSE",
      message: "Invalid upstream request target.",
      requestId,
    };
  }

  let response: Response;
  try {
    response = await fetch(url, {
      method: options.method,
      headers,
      body:
        options.method === "POST" || options.method === "PATCH"
          ? JSON.stringify(options.jsonBody ?? {})
          : undefined,
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(options.timeoutMs),
    });
  } catch (error) {
    if (isTimeoutError(error)) {
      return {
        ok: false,
        status: 504,
        code: "UPSTREAM_TIMEOUT",
        message: "The backend service timed out while processing the request.",
        requestId,
      };
    }
    // Redirect errors ("redirect: error" throws TypeError) and connection failures
    // return safe generic errors without leaking upstream URL or token details.
    if (
      error instanceof Error &&
      /redirect/i.test(error.message)
    ) {
      return {
        ok: false,
        status: 502,
        code: "INVALID_UPSTREAM_RESPONSE",
        message: "The backend service returned an unexpected response.",
        requestId,
      };
    }
    return {
      ok: false,
      status: 503,
      code: "BACKEND_UNAVAILABLE",
      message: "The backend service is temporarily unavailable.",
      requestId,
    };
  }

  // Defense-in-depth if a test mock returns a 3xx Response directly.
  if (response.status >= 300 && response.status < 400) {
    return {
      ok: false,
      status: 502,
      code: "INVALID_UPSTREAM_RESPONSE",
      message: "The backend service returned an unexpected response.",
      requestId,
    };
  }

  const upstreamRequestId = sanitizeRequestId(
    response.headers.get("x-request-id") ?? requestId,
  );
  const retryAfter = sanitizeRetryAfter(response.headers.get("retry-after"));

  let data: unknown;
  try {
    data = await response.json();
  } catch {
    return {
      ok: false,
      status: 502,
      code: "INVALID_UPSTREAM_RESPONSE",
      message: "The backend service returned an unexpected response.",
      requestId: upstreamRequestId,
    };
  }

  return {
    ok: true,
    status: response.status,
    data,
    requestId: upstreamRequestId,
    retryAfter,
    secretsToScrub,
  };
}
