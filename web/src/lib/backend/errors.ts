import "server-only";

import type { NextResponse } from "next/server";

import { noStoreJson } from "@/lib/auth/http.server";
import {
  readSessionCookieFromRequest,
  verifySessionToken,
  type VerifiedSession,
} from "@/lib/auth/session.server";
import {
  ALLOWED_BACKEND_ERROR_CODES,
  type ValidationIssueSummaryDTO,
} from "@/lib/backend/contracts";
import { parseSanitizedIssues } from "@/lib/backend/validation";
import { getSessionVerificationSecrets } from "@/lib/env.server";

const SAFE_ERROR_MESSAGES: Record<string, string> = {
  INVALID_REQUEST: "The request could not be processed as submitted.",
  INVALID_INPUT: "The submitted input parameters are invalid.",
  UNAUTHORIZED: "Authentication is required.",
  FORBIDDEN: "Request could not be verified.",
  NOT_FOUND: "The requested resource was not found.",
  CONFLICT: "The request conflicted with the current state of the resource.",
  PAYLOAD_TOO_LARGE: "Request body exceeds the maximum allowed size.",
  RATE_LIMITED: "Rate limit exceeded. Please wait before retrying.",
  SQL_VALIDATION_FAILED:
    "Generated SQL did not pass read-only schema validation.",
  EXECUTION_REJECTED:
    "Query execution was rejected by security validation checks.",
  EXECUTOR_BUSY:
    "Query execution capacity is currently busy. Please retry shortly.",
  QUERY_TIMEOUT: "Query execution exceeded the configured timeout.",
  LLM_RATE_LIMITED: "AI service rate limit exceeded. Please retry shortly.",
  LLM_TIMEOUT: "AI service request timed out. Please try again.",
  LLM_UNAVAILABLE: "AI service is currently unavailable.",
  LLM_UPSTREAM_ERROR:
    "AI service returned an invalid or unavailable response.",
  DATABASE_UNAVAILABLE: "Database service is currently unavailable.",
  METADATA_DB_UNAVAILABLE:
    "Query history and saved queries persistence is currently unavailable.",
  EXECUTION_FAILED: "Query execution failed safely.",
  BACKEND_UNAVAILABLE: "The backend service is temporarily unavailable.",
  UPSTREAM_TIMEOUT: "The backend service timed out while processing the request.",
  INVALID_UPSTREAM_RESPONSE:
    "The backend service returned an unexpected response.",
  INTERNAL_SERVER_ERROR: "An unexpected internal error occurred.",
};

function defaultCodeForStatus(status: number): string {
  switch (status) {
    case 400:
      return "INVALID_REQUEST";
    case 401:
      return "UNAUTHORIZED";
    case 403:
      return "FORBIDDEN";
    case 404:
      return "NOT_FOUND";
    case 409:
      return "CONFLICT";
    case 413:
      return "PAYLOAD_TOO_LARGE";
    case 422:
      return "INVALID_REQUEST";
    case 429:
      return "RATE_LIMITED";
    case 502:
      return "INVALID_UPSTREAM_RESPONSE";
    case 503:
      return "BACKEND_UNAVAILABLE";
    case 504:
      return "UPSTREAM_TIMEOUT";
    default:
      return "INTERNAL_SERVER_ERROR";
  }
}

export function buildSafeResponseHeaders(options: {
  requestId?: string | null;
  retryAfter?: string | null;
}): Record<string, string> {
  const headers: Record<string, string> = {};
  if (options.requestId) {
    headers["X-Request-ID"] = options.requestId;
  }
  if (options.retryAfter) {
    headers["Retry-After"] = options.retryAfter;
  }
  return headers;
}

export function bffSuccessResponse<T>(
  data: T,
  options: {
    status?: number;
    requestId?: string | null;
    retryAfter?: string | null;
  } = {},
): NextResponse {
  return noStoreJson(
    { success: true, data },
    {
      status: options.status ?? 200,
      headers: buildSafeResponseHeaders(options),
    },
  );
}

export function bffErrorResponse(
  status: number,
  code: string,
  message?: string,
  options: {
    requestId?: string | null;
    retryAfter?: string | null;
    issues?: readonly ValidationIssueSummaryDTO[];
    data?: unknown;
  } = {},
): NextResponse {
  const resolvedCode = code || defaultCodeForStatus(status);
  const resolvedMessage =
    message ??
    SAFE_ERROR_MESSAGES[resolvedCode] ??
    "The request could not be completed.";
  const errorPayload: {
    code: string;
    message: string;
    requestId?: string;
    issues?: readonly ValidationIssueSummaryDTO[];
  } = {
    code: resolvedCode,
    message: resolvedMessage,
  };
  if (options.requestId) {
    errorPayload.requestId = options.requestId;
  }
  if (options.issues && options.issues.length > 0) {
    errorPayload.issues = options.issues;
  }

  const body: {
    success: false;
    error: typeof errorPayload;
    data?: unknown;
  } = {
    success: false,
    error: errorPayload,
  };
  if (options.data !== undefined) {
    body.data = options.data;
  }

  return noStoreJson(body, {
    status,
    headers: buildSafeResponseHeaders(options),
  });
}

/**
 * Enforce Stage 3.1 signed session authentication on every BFF endpoint.
 * Fails closed without exposing configuration or signing details.
 */
export function requireAuthenticatedSession(
  request: Request,
): { readonly ok: true; readonly session: VerifiedSession } | { readonly ok: false; readonly response: NextResponse } {
  let secrets: readonly string[];
  try {
    secrets = getSessionVerificationSecrets();
  } catch {
    return {
      ok: false,
      response: bffErrorResponse(401, "UNAUTHORIZED"),
    };
  }
  if (secrets.length === 0) {
    return {
      ok: false,
      response: bffErrorResponse(401, "UNAUTHORIZED"),
    };
  }

  const token = readSessionCookieFromRequest(request);
  const verified = verifySessionToken(token, secrets);
  if (!verified) {
    return {
      ok: false,
      response: bffErrorResponse(401, "UNAUTHORIZED"),
    };
  }

  return { ok: true, session: verified };
}

/**
 * Map a non-OK FastAPI ErrorAPIResponse envelope strictly without blindly
 * forwarding raw upstream bodies, credentials, or internal URLs.
 */
export function mapUpstreamErrorResponse(
  status: number,
  rawBody: unknown,
  options: {
    requestId?: string | null;
    retryAfter?: string | null;
    secretsToScrub?: readonly string[];
  },
): NextResponse {
  // Never reveal whether upstream auth failed due to missing vs wrong API_ACCESS_TOKEN.
  if (status === 401) {
    return bffErrorResponse(
      502,
      "INVALID_UPSTREAM_RESPONSE",
      "The backend rejected the server authentication request.",
      { requestId: options.requestId },
    );
  }

  const mappedStatus =
    status === 400 ||
    status === 403 ||
    status === 404 ||
    status === 409 ||
    status === 413 ||
    status === 422 ||
    status === 429 ||
    status === 500 ||
    status === 502 ||
    status === 503 ||
    status === 504
      ? status
      : 502;

  let code = defaultCodeForStatus(mappedStatus);
  let issues: ValidationIssueSummaryDTO[] = [];

  if (
    typeof rawBody === "object" &&
    rawBody !== null &&
    !Array.isArray(rawBody)
  ) {
    const errorObj = (rawBody as { error?: unknown }).error;
    if (
      typeof errorObj === "object" &&
      errorObj !== null &&
      !Array.isArray(errorObj)
    ) {
      const candidateCode = (errorObj as { code?: unknown }).code;
      if (
        typeof candidateCode === "string" &&
        ALLOWED_BACKEND_ERROR_CODES.has(candidateCode)
      ) {
        code = candidateCode;
      }
      if (mappedStatus === 422) {
        issues = parseSanitizedIssues(
          (errorObj as { issues?: unknown }).issues,
          options.secretsToScrub,
        );
      }
    }
  }

  return bffErrorResponse(mappedStatus, code, SAFE_ERROR_MESSAGES[code], {
    requestId: options.requestId,
    retryAfter: mappedStatus === 429 ? options.retryAfter : null,
    issues,
  });
}
