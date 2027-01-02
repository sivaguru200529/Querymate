import "server-only";

import { createHash, createHmac, randomBytes, timingSafeEqual } from "node:crypto";

export const SESSION_TTL_SECONDS = 8 * 60 * 60; // 8 hours maximum lifetime
export const PROD_SESSION_COOKIE_NAME = "__Host-querymate_session";
export const DEV_SESSION_COOKIE_NAME = "querymate_session";

const SESSION_VERSION = 1;
const SESSION_SUBJECT = "demo";
const MAX_CLOCK_SKEW_SECONDS = 60;
const MAX_COOKIE_TOKEN_LENGTH = 1024;
const KEY_DERIVATION_LABEL = "querymate-session-v1:";
const BASE64URL_RE = /^[A-Za-z0-9_-]+$/;

export interface SessionPayload {
  readonly v: typeof SESSION_VERSION;
  readonly sub: typeof SESSION_SUBJECT;
  readonly iat: number;
  readonly exp: number;
  readonly jti: string;
}

export interface VerifiedSession {
  readonly payload: SessionPayload;
  readonly expiresAt: string;
}

export function isProductionCookieEnv(): boolean {
  return process.env.NODE_ENV === "production";
}

export function getSessionCookieName(
  isProduction: boolean = isProductionCookieEnv(),
): string {
  return isProduction ? PROD_SESSION_COOKIE_NAME : DEV_SESSION_COOKIE_NAME;
}

function deriveSigningKey(secret: string): Buffer {
  return createHash("sha256")
    .update(KEY_DERIVATION_LABEL, "utf8")
    .update(secret, "utf8")
    .digest();
}

function computeSignature(encodedPayload: string, secret: string): Buffer {
  const key = deriveSigningKey(secret);
  return createHmac("sha256", key).update(encodedPayload, "ascii").digest();
}

function isValidPayload(value: unknown, nowSeconds: number): value is SessionPayload {
  if (typeof value !== "object" || value === null || Array.isArray(value)) {
    return false;
  }
  const obj = value as Record<string, unknown>;
  const keys = Object.keys(obj);
  if (keys.length !== 5) {
    return false;
  }
  if (obj.v !== SESSION_VERSION || obj.sub !== SESSION_SUBJECT) {
    return false;
  }
  if (
    typeof obj.iat !== "number" ||
    typeof obj.exp !== "number" ||
    !Number.isInteger(obj.iat) ||
    !Number.isInteger(obj.exp)
  ) {
    return false;
  }
  if (
    typeof obj.jti !== "string" ||
    obj.jti.length < 16 ||
    obj.jti.length > 64 ||
    !BASE64URL_RE.test(obj.jti)
  ) {
    return false;
  }
  if (obj.exp <= obj.iat || obj.exp - obj.iat > SESSION_TTL_SECONDS) {
    return false;
  }
  if (obj.iat > nowSeconds + MAX_CLOCK_SKEW_SECONDS) {
    return false;
  }
  if (nowSeconds >= obj.exp) {
    return false;
  }
  return true;
}

/**
 * Create a fresh HMAC-SHA256 signed stateless session token with a random jti.
 *
 * Stateless logout limitation: clearing the browser cookie prevents the browser
 * from sending it again, but a previously copied cookie remains valid until
 * `exp` unless QUERYMATE_SESSION_SECRET (and _PREVIOUS) are rotated.
 */
export function createSessionToken(
  secret: string,
  nowMs: number = Date.now(),
): { readonly token: string; readonly payload: SessionPayload; readonly expiresAt: string } {
  const iat = Math.floor(nowMs / 1000);
  const exp = iat + SESSION_TTL_SECONDS;
  const payload: SessionPayload = {
    v: SESSION_VERSION,
    sub: SESSION_SUBJECT,
    iat,
    exp,
    jti: randomBytes(16).toString("base64url"),
  };
  const encodedPayload = Buffer.from(JSON.stringify(payload), "utf8").toString(
    "base64url",
  );
  const signature = computeSignature(encodedPayload, secret).toString("base64url");
  return {
    token: `${encodedPayload}.${signature}`,
    payload,
    expiresAt: new Date(exp * 1000).toISOString(),
  };
}

/**
 * Verify signature (constant-time) against current and optional previous secret,
 * validate payload shape, and enforce expiration.
 */
export function verifySessionToken(
  token: string | null | undefined,
  verificationSecrets: readonly string[],
  nowMs: number = Date.now(),
): VerifiedSession | null {
  if (
    !token ||
    typeof token !== "string" ||
    token.length > MAX_COOKIE_TOKEN_LENGTH ||
    verificationSecrets.length === 0
  ) {
    return null;
  }

  const parts = token.split(".");
  if (parts.length !== 2) {
    return null;
  }

  const encodedPayload = parts[0];
  const encodedSig = parts[1];
  if (
    !encodedPayload ||
    !encodedSig ||
    !BASE64URL_RE.test(encodedPayload) ||
    !BASE64URL_RE.test(encodedSig)
  ) {
    return null;
  }

  let presentedSig: Buffer;
  try {
    presentedSig = Buffer.from(encodedSig, "base64url");
  } catch {
    return null;
  }

  if (presentedSig.length !== 32) {
    return null;
  }

  let signatureValid = false;
  for (const secret of verificationSecrets) {
    if (!secret) {
      continue;
    }
    const expectedSig = computeSignature(encodedPayload, secret);
    if (
      expectedSig.length === presentedSig.length &&
      timingSafeEqual(expectedSig, presentedSig)
    ) {
      signatureValid = true;
    }
  }
  if (!signatureValid) {
    return null;
  }

  let decoded: unknown;
  try {
    const jsonText = Buffer.from(encodedPayload, "base64url").toString("utf8");
    decoded = JSON.parse(jsonText);
  } catch {
    return null;
  }

  const nowSeconds = Math.floor(nowMs / 1000);
  if (!isValidPayload(decoded, nowSeconds)) {
    return null;
  }

  return {
    payload: decoded,
    expiresAt: new Date(decoded.exp * 1000).toISOString(),
  };
}

/**
 * Extract the QueryMate session cookie from a raw Cookie header safely.
 */
export function readSessionCookieFromRequest(
  request: Request,
  isProduction: boolean = isProductionCookieEnv(),
): string | null {
  const cookieHeader = request.headers.get("cookie");
  if (!cookieHeader) {
    return null;
  }
  const targetName = getSessionCookieName(isProduction);
  const pairs = cookieHeader.split(";");
  let found: string | null = null;
  for (const pair of pairs) {
    const eqIdx = pair.indexOf("=");
    if (eqIdx === -1) {
      continue;
    }
    const name = pair.slice(0, eqIdx).trim();
    if (name !== targetName) {
      continue;
    }
    // Fail closed if duplicate session cookies are present.
    if (found !== null) {
      return null;
    }
    const rawValue = pair.slice(eqIdx + 1).trim();
    if (!rawValue) {
      return null;
    }
    found = rawValue;
  }
  return found;
}

/**
 * Build Set-Cookie header value with no Domain attribute (required for __Host-).
 */
export function buildSessionSetCookieHeader(
  token: string,
  options: { readonly isProduction?: boolean; readonly maxAge?: number } = {},
): string {
  const isProd = options.isProduction ?? isProductionCookieEnv();
  const maxAge = options.maxAge ?? SESSION_TTL_SECONDS;
  const name = getSessionCookieName(isProd);
  const attributes = [
    `${name}=${token}`,
    "Path=/",
    "HttpOnly",
    "SameSite=Lax",
    `Max-Age=${Math.max(0, Math.floor(maxAge))}`,
  ];
  if (isProd) {
    attributes.push("Secure");
  }
  return attributes.join("; ");
}

export function buildClearSessionCookieHeader(
  isProduction: boolean = isProductionCookieEnv(),
): string {
  return buildSessionSetCookieHeader("", { isProduction, maxAge: 0 });
}
