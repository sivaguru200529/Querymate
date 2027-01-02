import {
  BACKEND_TIMEOUTS_MS,
  callBackendEndpoint,
} from "@/lib/backend/client.server";
import {
  bffErrorResponse,
  bffSuccessResponse,
  requireAuthenticatedSession,
} from "@/lib/backend/errors";
import { parseSanitizedHealthResponse } from "@/lib/backend/validation";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function GET(request: Request) {
  const auth = requireAuthenticatedSession(request);
  if (!auth.ok) {
    return auth.response;
  }

  const upstream = await callBackendEndpoint({
    endpoint: "health",
    method: "GET",
    requireAuth: false, // /health is public upstream; never attach API_ACCESS_TOKEN unnecessarily.
    timeoutMs: BACKEND_TIMEOUTS_MS.health,
    requestId: request.headers.get("x-request-id"),
  });

  if (!upstream.ok) {
    return bffErrorResponse(upstream.status, upstream.code, upstream.message, {
      requestId: upstream.requestId,
    });
  }

  if (upstream.status !== 200 && upstream.status !== 503) {
    return bffErrorResponse(
      502,
      "INVALID_UPSTREAM_RESPONSE",
      "The backend service returned an unexpected health status.",
      { requestId: upstream.requestId },
    );
  }

  const health = parseSanitizedHealthResponse(upstream.data, upstream.status);
  if (!health) {
    return bffErrorResponse(
      502,
      "INVALID_UPSTREAM_RESPONSE",
      "The backend service returned an invalid health payload.",
      { requestId: upstream.requestId },
    );
  }

  if (upstream.status === 503) {
    return bffErrorResponse(
      503,
      "DATABASE_UNAVAILABLE",
      "Backend is reachable, but the database service is currently unavailable.",
      {
        requestId: upstream.requestId,
        data: health,
      },
    );
  }

  return bffSuccessResponse(health, {
    status: 200,
    requestId: upstream.requestId,
  });
}
