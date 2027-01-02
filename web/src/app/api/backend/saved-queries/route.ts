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
  parseSavedQuery,
  parseSavedQueryList,
  validateSavedQueryCreateBody,
  validateSavedQueryListParams,
} from "@/lib/backend/persistence-validation";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function GET(request: Request) {
  const auth = requireAuthenticatedSession(request);
  if (!auth.ok) {
    return auth.response;
  }

  let parsedUrl: URL;
  try {
    parsedUrl = new URL(request.url);
  } catch {
    return bffErrorResponse(400, "INVALID_REQUEST", "Invalid request URL.");
  }

  const paramsCheck = validateSavedQueryListParams(parsedUrl);
  if (!paramsCheck.ok) {
    return bffErrorResponse(422, "INVALID_REQUEST", paramsCheck.message);
  }

  const queryParams: Record<string, string> = {};
  if (paramsCheck.data.limit) queryParams.limit = paramsCheck.data.limit;
  if (paramsCheck.data.cursor) queryParams.cursor = paramsCheck.data.cursor;
  if (paramsCheck.data.search) queryParams.search = paramsCheck.data.search;

  const upstream = await callBackendEndpoint({
    endpoint: "savedQueries",
    method: "GET",
    requireAuth: true,
    timeoutMs: BACKEND_TIMEOUTS_MS.persistence,
    requestId: request.headers.get("x-request-id"),
    queryParams: Object.keys(queryParams).length > 0 ? queryParams : undefined,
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

  const savedList = parseSavedQueryList(upstream.data);
  if (!savedList) {
    return bffErrorResponse(
      502,
      "INVALID_UPSTREAM_RESPONSE",
      "The backend service returned an invalid saved-queries payload.",
      { requestId: upstream.requestId },
    );
  }

  return bffSuccessResponse(savedList, {
    status: 200,
    requestId: upstream.requestId,
  });
}

export async function POST(request: Request) {
  const auth = requireAuthenticatedSession(request);
  if (!auth.ok) {
    return auth.response;
  }

  const csrf = verifyCsrfRequest(request);
  if (!csrf.ok) {
    return bffErrorResponse(403, "FORBIDDEN");
  }

  const rawBody = await readJsonBodyWithLimit(
    request,
    BACKEND_MAX_PERSISTENCE_BODY_BYTES,
  );
  if (!rawBody.ok) {
    return bffErrorResponse(rawBody.status, rawBody.code, rawBody.message);
  }

  const validatedBody = validateSavedQueryCreateBody(rawBody.data);
  if (!validatedBody.ok) {
    return bffErrorResponse(422, "INVALID_REQUEST", validatedBody.message);
  }

  const upstream = await callBackendEndpoint({
    endpoint: "savedQueries",
    method: "POST",
    requireAuth: true,
    timeoutMs: BACKEND_TIMEOUTS_MS.persistence,
    requestId: request.headers.get("x-request-id"),
    jsonBody: validatedBody.data,
  });

  if (!upstream.ok) {
    return bffErrorResponse(upstream.status, upstream.code, upstream.message, {
      requestId: upstream.requestId,
    });
  }

  if (upstream.status !== 201 && upstream.status !== 200) {
    return mapUpstreamErrorResponse(upstream.status, upstream.data, {
      requestId: upstream.requestId,
      retryAfter: upstream.retryAfter,
      secretsToScrub: upstream.secretsToScrub,
    });
  }

  const created = parseSavedQuery(upstream.data);
  if (!created) {
    return bffErrorResponse(
      502,
      "INVALID_UPSTREAM_RESPONSE",
      "The backend service returned an invalid saved-query payload.",
      { requestId: upstream.requestId },
    );
  }

  return bffSuccessResponse(created, {
    status: 201,
    requestId: upstream.requestId,
  });
}
