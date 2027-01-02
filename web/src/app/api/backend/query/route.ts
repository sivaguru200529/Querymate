import { verifyCsrfRequest } from "@/lib/auth/csrf.server";
import { readJsonBodyWithLimit } from "@/lib/auth/http.server";
import {
  BACKEND_TIMEOUTS_MS,
  callBackendEndpoint,
} from "@/lib/backend/client.server";
import { BACKEND_MAX_QUERY_BODY_BYTES } from "@/lib/backend/contracts";
import {
  bffErrorResponse,
  bffSuccessResponse,
  mapUpstreamErrorResponse,
  requireAuthenticatedSession,
} from "@/lib/backend/errors";
import {
  parseQueryResponse,
  validateQueryRequestBody,
} from "@/lib/backend/validation";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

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
    BACKEND_MAX_QUERY_BODY_BYTES,
  );
  if (!rawBody.ok) {
    return bffErrorResponse(rawBody.status, rawBody.code, rawBody.message);
  }

  const validatedBody = validateQueryRequestBody(rawBody.data);
  if (!validatedBody.ok) {
    return bffErrorResponse(400, "INVALID_REQUEST", validatedBody.message);
  }

  const upstream = await callBackendEndpoint({
    endpoint: "query",
    method: "POST",
    requireAuth: true,
    timeoutMs: BACKEND_TIMEOUTS_MS.query,
    requestId: request.headers.get("x-request-id"),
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

  const queryResponse = parseQueryResponse(upstream.data);
  if (!queryResponse) {
    return bffErrorResponse(
      502,
      "INVALID_UPSTREAM_RESPONSE",
      "The backend service returned an invalid query payload.",
      { requestId: upstream.requestId },
    );
  }

  return bffSuccessResponse(queryResponse, {
    status: 200,
    requestId: upstream.requestId,
  });
}
