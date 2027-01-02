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
  parseSchemaResponse,
  validateSchemaQueryParams,
} from "@/lib/backend/validation";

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

  const paramsCheck = validateSchemaQueryParams(parsedUrl);
  if (!paramsCheck.ok) {
    return bffErrorResponse(400, "INVALID_REQUEST", paramsCheck.message);
  }

  const queryParams: Record<string, string> = {};
  if (paramsCheck.data.schemaName) {
    queryParams.schema_name = paramsCheck.data.schemaName;
  }
  if (paramsCheck.data.refresh) {
    queryParams.refresh = "true";
  }

  const upstream = await callBackendEndpoint({
    endpoint: "schema",
    method: "GET",
    requireAuth: true,
    timeoutMs: BACKEND_TIMEOUTS_MS.schema,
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

  const schema = parseSchemaResponse(upstream.data);
  if (!schema) {
    return bffErrorResponse(
      502,
      "INVALID_UPSTREAM_RESPONSE",
      "The backend service returned an invalid schema payload.",
      { requestId: upstream.requestId },
    );
  }

  return bffSuccessResponse(schema, {
    status: 200,
    requestId: upstream.requestId,
  });
}
