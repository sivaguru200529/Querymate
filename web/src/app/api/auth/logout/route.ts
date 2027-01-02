import { verifyCsrfRequest } from "@/lib/auth/csrf.server";
import {
  LOGOUT_MAX_BODY_BYTES,
  authErrorResponse,
  noStoreJson,
  readJsonBodyWithLimit,
} from "@/lib/auth/http.server";
import { buildClearSessionCookieHeader } from "@/lib/auth/session.server";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/**
 * Clear the browser session cookie.
 *
 * Note: Because Stage 3.1 uses stateless HMAC-signed cookies without an
 * external revocation store, a previously copied cookie remains valid until
 * its `exp` timestamp unless QUERYMATE_SESSION_SECRET (and _PREVIOUS) are rotated.
 */
export async function POST(request: Request) {
  const csrf = verifyCsrfRequest(request);
  if (!csrf.ok) {
    return authErrorResponse(
      403,
      "FORBIDDEN",
      "Request could not be verified.",
    );
  }

  const parsedBody = await readJsonBodyWithLimit(request, LOGOUT_MAX_BODY_BYTES);
  if (!parsedBody.ok) {
    return authErrorResponse(
      parsedBody.status,
      parsedBody.code,
      parsedBody.message,
    );
  }

  const body = parsedBody.data;
  if (typeof body !== "object" || body === null || Array.isArray(body)) {
    return authErrorResponse(400, "INVALID_REQUEST", "Invalid request body.");
  }

  return noStoreJson(
    { authenticated: false },
    {
      status: 200,
      headers: { "Set-Cookie": buildClearSessionCookieHeader() },
    },
  );
}
