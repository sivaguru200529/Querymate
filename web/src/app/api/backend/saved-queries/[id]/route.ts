import { verifyCsrfRequest } from "@/lib/auth/csrf.server";
import { readJsonBodyWithLimit } from "@/lib/auth/http.server";
import {
  BACKEND_TIMEOUTS_MS,
  callBackendEndpoint,
} from "@/lib/backend/client.server";
import { BACKEND_MAX_PERSISTENCE_BODY_BYTES } from "@/lib/backend/contracts";
import {
  bffErrorResponse,
  bffSuccessResponse,
  mapUpstreamErrorResponse,
  requireAuthenticatedSession,
} from "@/lib/backend/errors";
import {
  isValidUuid,
  parseSavedQuery,
  parseSavedQueryDelete,
  validateSavedQueryUpdateBody,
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
    return bffErrorResponse(422, "INVALID_REQUEST", "Invalid saved-query identifier.");
  }

  const upstream = await callBackendEndpoint({
    endpoint: "savedQueries",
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

  const item = parseSavedQuery(upstream.data);
  if (!item) {
    return bffErrorResponse(
      502,
      "INVALID_UPSTREAM_RESPONSE",
      "The backend service returned an invalid saved-query payload.",
      { requestId: upstream.requestId },
    );
  }

  return bffSuccessResponse(item, {
    status: 200,
    requestId: upstream.requestId,
  });
}

export async function PATCH(request: Request, context: RouteContext) {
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
    return bffErrorResponse(422, "INVALID_REQUEST", "Invalid saved-query identifier.");
  }

  const rawBody = await readJsonBodyWithLimit(
    request,
    BACKEND_MAX_PERSISTENCE_BODY_BYTES,
  );
  if (!rawBody.ok) {
    return bffErrorResponse(rawBody.status, rawBody.code, rawBody.message);
  }

  const validatedBody = validateSavedQueryUpdateBody(rawBody.data);
  if (!validatedBody.ok) {
    return bffErrorResponse(422, "INVALID_REQUEST", validatedBody.message);
  }

  const upstream = await callBackendEndpoint({
    endpoint: "savedQueries",
    method: "PATCH",
    requireAuth: true,
    timeoutMs: BACKEND_TIMEOUTS_MS.persistence,
    requestId: request.headers.get("x-request-id"),
    pathId: id,
    jsonBody: validatedBody.data,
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

  const updated = parseSavedQuery(upstream.data);
  if (!updated) {
    return bffErrorResponse(
      502,
      "INVALID_UPSTREAM_RESPONSE",
      "The backend service returned an invalid saved-query payload.",
      { requestId: upstream.requestId },
    );
  }

  return bffSuccessResponse(updated, {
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
    return bffErrorResponse(422, "INVALID_REQUEST", "Invalid saved-query identifier.");
  }

  const upstream = await callBackendEndpoint({
    endpoint: "savedQueries",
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

  const deleted = parseSavedQueryDelete(upstream.data);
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
