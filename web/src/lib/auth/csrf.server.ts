import "server-only";

export const CSRF_HEADER_NAME = "X-QueryMate-Requested-With";
export const CSRF_HEADER_VALUE = "1";

export type CsrfCheckResult =
  | { readonly ok: true }
  | { readonly ok: false; readonly reason: string };

function getExpectedOrigin(request: Request): string | null {
  const forwardedHost = request.headers.get("x-forwarded-host")?.split(",")[0]?.trim();
  const hostHeader = forwardedHost || request.headers.get("host")?.trim();
  let urlProto: string | null = null;
  let urlHost: string | null = null;

  try {
    const parsedUrl = new URL(request.url);
    urlProto = parsedUrl.protocol;
    urlHost = parsedUrl.host;
  } catch {
    urlProto = null;
    urlHost = null;
  }

  const forwardedProto = request.headers
    .get("x-forwarded-proto")
    ?.split(",")[0]
    ?.trim()
    .toLowerCase();

  const protocol =
    forwardedProto === "https" || forwardedProto === "http"
      ? `${forwardedProto}:`
      : urlProto;
  const host = hostHeader || urlHost;

  if (!protocol || !host) {
    return null;
  }

  try {
    return new URL(`${protocol}//${host}`).origin;
  } catch {
    return null;
  }
}

function isJsonContentType(request: Request): boolean {
  const raw = request.headers.get("content-type");
  if (!raw) {
    return false;
  }
  const mediaType = raw.split(";", 1)[0]?.trim().toLowerCase();
  return mediaType === "application/json";
}

/**
 * Enforce strict defense-in-depth CSRF checks for state-changing BFF POST routes:
 * 1. Content-Type: application/json
 * 2. Custom header X-QueryMate-Requested-With: 1
 * 3. Sec-Fetch-Site must not be "cross-site"
 * 4. Origin header must exist and match the request's expected origin exactly
 */
export function verifyCsrfRequest(request: Request): CsrfCheckResult {
  if (!isJsonContentType(request)) {
    return { ok: false, reason: "invalid_content_type" };
  }

  const customHeader = request.headers.get(CSRF_HEADER_NAME);
  if (customHeader !== CSRF_HEADER_VALUE) {
    return { ok: false, reason: "missing_csrf_header" };
  }

  const fetchSite = request.headers.get("sec-fetch-site")?.trim().toLowerCase();
  if (fetchSite === "cross-site") {
    return { ok: false, reason: "cross_site_fetch" };
  }

  const rawOrigin = request.headers.get("origin")?.trim();
  if (!rawOrigin || rawOrigin === "null") {
    return { ok: false, reason: "missing_origin" };
  }

  let presentedOrigin: string;
  try {
    presentedOrigin = new URL(rawOrigin).origin;
  } catch {
    return { ok: false, reason: "invalid_origin" };
  }

  const expectedOrigin = getExpectedOrigin(request);
  if (!expectedOrigin || presentedOrigin !== expectedOrigin) {
    return { ok: false, reason: "origin_mismatch" };
  }

  return { ok: true };
}
