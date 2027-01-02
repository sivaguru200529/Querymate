import { verifyCsrfRequest } from "@/lib/auth/csrf.server";
import {
  BACKEND_TIMEOUTS_MS,
  callBackendEndpoint,
} from "@/lib/backend/client.server";
import {
  bffErrorResponse,
  bffSuccessResponse,
  mapUpstreamErrorResponse,
  requireAuthenticatedSession,
} from "@/lib/backend/errors";
import {
  isValidUuid,
  parseQueryHistoryDelete,
  parseQueryHistoryItem,
} from "@/lib/backend/persistence-validation";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

interface RouteContext {
  params: Promise<{ id: string }>;
}

export async function GET(request: Request, context: RouteContext) {
  const auth = requireAuthenticatedSession(request);
  if (!auth.ok) {
    return auth.response;
  }

  const { id } = await context.params;
  if (!isValidUuid(id)) {
    return bffErrorResponse(422, "INVALID_REQUEST", "Invalid history identifier.");
  }

  const upstream = await callBackendEndpoint({
    endpoint: "history",
    method: "GET",
    requireAuth: true,
    timeoutMs: BACKEND_TIMEOUTS_MS.persistence,
    requestId: request.headers.get("x-request-id"),
    pathId: id,
  });

  if (!upstream.ok) {
    return bffErrorResponse(upstream.status, upstream.code, upstream.message, {
      requestId: upstream.requestId,
    });
  }

  if (upstream.status !== 200) {
    return mapUpstreamErrorResponse(upstream.status, upstream.data, {
      requestId: upstream.requestId,
      retryAfter: upstream.retryAfter,
      secretsToScrub: upstream.secretsToScrub,
    });
  }

  const item = parseQueryHistoryItem(upstream.data);
  if (!item) {
    return bffErrorResponse(
      502,
      "INVALID_UPSTREAM_RESPONSE",
      "The backend service returned an invalid history entry payload.",
      { requestId: upstream.requestId },
    );
  }

  return bffSuccessResponse(item, {
    status: 200,
    requestId: upstream.requestId,
  });
}

export async function DELETE(request: Request, context: RouteContext) {
  const auth = requireAuthenticatedSession(request);
  if (!auth.ok) {
    return auth.response;
  }

  const csrf = verifyCsrfRequest(request);
  if (!csrf.ok) {
    return bffErrorResponse(403, "FORBIDDEN");
  }

  const { id } = await context.params;
  if (!isValidUuid(id)) {
    return bffErrorResponse(422, "INVALID_REQUEST", "Invalid history identifier.");
  }

  const upstream = await callBackendEndpoint({
    endpoint: "history",
    method: "DELETE",
    requireAuth: true,
    timeoutMs: BACKEND_TIMEOUTS_MS.persistence,
    requestId: request.headers.get("x-request-id"),
    pathId: id,
  });

  if (!upstream.ok) {
    return bffErrorResponse(upstream.status, upstream.code, upstream.message, {
      requestId: upstream.requestId,
    });
  }

  if (upstream.status !== 200) {
    return mapUpstreamErrorResponse(upstream.status, upstream.data, {
      requestId: upstream.requestId,
      retryAfter: upstream.retryAfter,
      secretsToScrub: upstream.secretsToScrub,
    });
  }

  const deleted = parseQueryHistoryDelete(upstream.data);
  if (!deleted) {
    return bffErrorResponse(
      502,
      "INVALID_UPSTREAM_RESPONSE",
      "The backend service returned an invalid delete response.",
      { requestId: upstream.requestId },
    );
  }

  return bffSuccessResponse(deleted, {
    status: 200,
    requestId: upstream.requestId,
  });
}
