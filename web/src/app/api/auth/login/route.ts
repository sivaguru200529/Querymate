import { verifyCsrfRequest } from "@/lib/auth/csrf.server";
import {
  LOGIN_MAX_BODY_BYTES,
  authErrorResponse,
  noStoreJson,
  readJsonBodyWithLimit,
} from "@/lib/auth/http.server";
import { verifyDemoPasscode } from "@/lib/auth/passcode.server";
import {
  extractRateLimitClientKey,
  getLoginRateLimiter,
} from "@/lib/auth/rate-limit.server";
import {
  buildSessionSetCookieHeader,
  createSessionToken,
} from "@/lib/auth/session.server";
import { getAuthEnv } from "@/lib/env.server";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function POST(request: Request) {
  const csrf = verifyCsrfRequest(request);
  if (!csrf.ok) {
    return authErrorResponse(
      403,
      "FORBIDDEN",
      "Request could not be verified.",
    );
  }

  const parsedBody = await readJsonBodyWithLimit(request, LOGIN_MAX_BODY_BYTES);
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

  const keys = Object.keys(body);
  if (keys.length !== 1 || keys[0] !== "passcode") {
    return authErrorResponse(400, "INVALID_REQUEST", "Invalid request body.");
  }

  const submittedPasscode = (body as { passcode?: unknown }).passcode;
  if (typeof submittedPasscode !== "string" || submittedPasscode.length === 0) {
    return authErrorResponse(
      400,
      "INVALID_REQUEST",
      "Please enter a passcode.",
    );
  }

  // Load auth configuration safely without leaking which env variable is absent or invalid.
  let authEnv;
  try {
    authEnv = getAuthEnv();
  } catch {
    return authErrorResponse(
      503,
      "AUTH_UNAVAILABLE",
      "Authentication is currently unavailable.",
    );
  }

  const limiter = getLoginRateLimiter();
  const clientKey = extractRateLimitClientKey(request);
  const preCheck = limiter.isLimited(clientKey);
  if (!preCheck.allowed) {
    return authErrorResponse(
      429,
      "RATE_LIMITED",
      "Too many failed sign-in attempts. Please try again later.",
      { "Retry-After": String(preCheck.retryAfterSeconds) },
    );
  }

  const valid = verifyDemoPasscode(submittedPasscode, authEnv.demoPasscode);
  if (!valid) {
    const decision = limiter.recordFailure(clientKey);
    if (!decision.allowed) {
      return authErrorResponse(
        429,
        "RATE_LIMITED",
        "Too many failed sign-in attempts. Please try again later.",
        { "Retry-After": String(decision.retryAfterSeconds) },
      );
    }
    return authErrorResponse(
      401,
      "UNAUTHORIZED",
      "Invalid passcode.",
    );
  }

  // Always mint a fresh token with a new random jti (prevents session fixation).
  const session = createSessionToken(authEnv.sessionSecret);
  const setCookie = buildSessionSetCookieHeader(session.token);

  return noStoreJson(
    {
      authenticated: true,
      expiresAt: session.expiresAt,
    },
    {
      status: 200,
      headers: { "Set-Cookie": setCookie },
    },
  );
}
