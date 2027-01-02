// @vitest-environment node
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("server-only", () => ({}));

import { POST as loginPost } from "@/app/api/auth/login/route";
import { POST as logoutPost } from "@/app/api/auth/logout/route";
import { GET as sessionGet } from "@/app/api/auth/session/route";
import {
  CSRF_HEADER_NAME,
  CSRF_HEADER_VALUE,
  verifyCsrfRequest,
} from "@/lib/auth/csrf.server";
import { verifyDemoPasscode } from "@/lib/auth/passcode.server";
import {
  LoginRateLimiter,
  getLoginRateLimiter,
} from "@/lib/auth/rate-limit.server";
import {
  PROD_SESSION_COOKIE_NAME,
  SESSION_TTL_SECONDS,
  buildClearSessionCookieHeader,
  buildSessionSetCookieHeader,
  createSessionToken,
  readSessionCookieFromRequest,
  verifySessionToken,
} from "@/lib/auth/session.server";
import {
  ServerEnvError,
  getAuthEnv,
  getSafeServerEnvSummary,
  getSessionVerificationSecrets,
} from "@/lib/env.server";

const TEST_PASSCODE = "super-demo-pass-2026!";
const TEST_SECRET = "a1b2c3d4e5f6g7h8i9j0k1l2m3n4o5p6q7r8s9t0";
const TEST_PREV_SECRET = "z9y8x7w6v5u4t3s2r1q0p9o8n7m6l5k4j3i2h1g0";
const BASE_ORIGIN = "http://localhost:3000";

function makeJsonPost(
  path: string,
  body: unknown,
  overrides: {
    headers?: Record<string, string>;
    rawBody?: string;
    ip?: string;
  } = {},
): Request {
  const headers: Record<string, string> = {
    "content-type": "application/json",
    origin: BASE_ORIGIN,
    host: "localhost:3000",
    [CSRF_HEADER_NAME]: CSRF_HEADER_VALUE,
    "x-forwarded-for": overrides.ip ?? "203.0.113.10",
    ...overrides.headers,
  };
  return new Request(`${BASE_ORIGIN}${path}`, {
    method: "POST",
    headers,
    body: overrides.rawBody ?? JSON.stringify(body),
  });
}

describe("Stage 3.1 Auth Env & Session Libraries", () => {
  it("enforces distinct dedicated session signing keys and hides secrets", () => {
    expect(() => getAuthEnv({})).toThrow(ServerEnvError);
    expect(() =>
      getAuthEnv({
        QUERYMATE_DEMO_PASSCODE: TEST_SECRET,
        QUERYMATE_SESSION_SECRET: TEST_SECRET,
      }),
    ).toThrow(/distinct/i);

    expect(() =>
      getAuthEnv({
        QUERYMATE_DEMO_PASSCODE: TEST_PASSCODE,
        API_ACCESS_TOKEN: TEST_SECRET,
        QUERYMATE_SESSION_SECRET: TEST_SECRET,
      }),
    ).toThrow(/distinct/i);

    try {
      getAuthEnv({
        QUERYMATE_DEMO_PASSCODE: TEST_PASSCODE,
        QUERYMATE_SESSION_SECRET: "too-short-secret",
      });
    } catch (err) {
      expect(err).toBeInstanceOf(ServerEnvError);
      expect((err as Error).message).not.toContain("too-short-secret");
    }

    const secrets = getSessionVerificationSecrets({
      QUERYMATE_DEMO_PASSCODE: TEST_PASSCODE,
      QUERYMATE_SESSION_SECRET: TEST_SECRET,
      QUERYMATE_SESSION_SECRET_PREVIOUS: TEST_PREV_SECRET,
    });
    expect(secrets).toEqual([TEST_SECRET, TEST_PREV_SECRET]);

    const summary = getSafeServerEnvSummary({
      QUERYMATE_DEMO_PASSCODE: TEST_PASSCODE,
      QUERYMATE_SESSION_SECRET: TEST_SECRET,
    });
    expect(summary.sessionSecretConfigured).toBe(true);
    expect(summary.sessionSecretPreviousConfigured).toBe(false);
    expect(JSON.stringify(summary)).not.toContain(TEST_SECRET);
    expect(JSON.stringify(summary)).not.toContain(TEST_PASSCODE);
  });

  it("verifies demo passcodes in constant time and rejects invalid shapes", () => {
    expect(verifyDemoPasscode(TEST_PASSCODE, TEST_PASSCODE)).toBe(true);
    expect(verifyDemoPasscode("wrong-passcode", TEST_PASSCODE)).toBe(false);
    expect(verifyDemoPasscode("", TEST_PASSCODE)).toBe(false);
    expect(verifyDemoPasscode(12345678, TEST_PASSCODE)).toBe(false);
    expect(verifyDemoPasscode("a".repeat(300), TEST_PASSCODE)).toBe(false);
  });

  it("creates, rotates, verifies, rotates keys, and expires HMAC session tokens", () => {
    const now = Date.UTC(2026, 11, 30, 12, 0, 0);
    const s1 = createSessionToken(TEST_SECRET, now);
    const s2 = createSessionToken(TEST_SECRET, now);
    expect(s1.payload.jti).not.toBe(s2.payload.jti);
    expect(s1.payload.exp - s1.payload.iat).toBe(SESSION_TTL_SECONDS);

    // Valid token
    const verified = verifySessionToken(s1.token, [TEST_SECRET], now + 60_000);
    expect(verified?.payload.jti).toBe(s1.payload.jti);

    // Key rotation: token signed with previous secret remains valid
    const oldToken = createSessionToken(TEST_PREV_SECRET, now);
    expect(
      verifySessionToken(oldToken.token, [TEST_SECRET, TEST_PREV_SECRET], now),
    ).not.toBeNull();
    expect(verifySessionToken(oldToken.token, [TEST_SECRET], now)).toBeNull();

    // Tampered payload
    const [, sig] = s1.token.split(".");
    const tamperedPayload = Buffer.from(
      JSON.stringify({ ...s1.payload, sub: "admin" }),
      "utf8",
    ).toString("base64url");
    expect(
      verifySessionToken(`${tamperedPayload}.${sig}`, [TEST_SECRET], now),
    ).toBeNull();

    // Expired token
    expect(
      verifySessionToken(
        s1.token,
        [TEST_SECRET],
        now + SESSION_TTL_SECONDS * 1000,
      ),
    ).toBeNull();

    // Malformed tokens
    expect(verifySessionToken("invalid", [TEST_SECRET], now)).toBeNull();
    expect(verifySessionToken("a.b.c", [TEST_SECRET], now)).toBeNull();
    expect(verifySessionToken("", [TEST_SECRET], now)).toBeNull();
  });

  it("builds production __Host- cookies without Domain and rejects duplicate cookies", () => {
    const setCookieProd = buildSessionSetCookieHeader("abc.def", {
      isProduction: true,
    });
    expect(setCookieProd).toContain(`${PROD_SESSION_COOKIE_NAME}=abc.def`);
    expect(setCookieProd).toContain("HttpOnly");
    expect(setCookieProd).toContain("Secure");
    expect(setCookieProd).toContain("SameSite=Lax");
    expect(setCookieProd).toContain("Path=/");
    expect(setCookieProd).toContain(`Max-Age=${SESSION_TTL_SECONDS}`);
    expect(setCookieProd).not.toMatch(/Domain=/i);

    const clearProd = buildClearSessionCookieHeader(true);
    expect(clearProd).toContain(`${PROD_SESSION_COOKIE_NAME}=`);
    expect(clearProd).toContain("Max-Age=0");
    expect(clearProd).toContain("Secure");

    const dupReq = new Request(BASE_ORIGIN, {
      headers: {
        cookie: `${PROD_SESSION_COOKIE_NAME}=one; ${PROD_SESSION_COOKIE_NAME}=two`,
      },
    });
    expect(readSessionCookieFromRequest(dupReq, true)).toBeNull();
  });

  it("enforces strict CSRF checks", () => {
    const okReq = makeJsonPost("/api/auth/login", { passcode: "x" });
    expect(verifyCsrfRequest(okReq).ok).toBe(true);

    const missingOrigin = makeJsonPost(
      "/api/auth/login",
      { passcode: "x" },
      { headers: { origin: "" } },
    );
    expect(verifyCsrfRequest(missingOrigin).ok).toBe(false);

    const wrongOrigin = makeJsonPost(
      "/api/auth/login",
      { passcode: "x" },
      { headers: { origin: "https://evil.example.com" } },
    );
    expect(verifyCsrfRequest(wrongOrigin).ok).toBe(false);

    const crossSite = makeJsonPost(
      "/api/auth/login",
      { passcode: "x" },
      { headers: { "sec-fetch-site": "cross-site" } },
    );
    expect(verifyCsrfRequest(crossSite).ok).toBe(false);

    const missingCsrfHeader = makeJsonPost(
      "/api/auth/login",
      { passcode: "x" },
      { headers: { [CSRF_HEADER_NAME]: "" } },
    );
    expect(verifyCsrfRequest(missingCsrfHeader).ok).toBe(false);

    const wrongContentType = makeJsonPost(
      "/api/auth/login",
      { passcode: "x" },
      { headers: { "content-type": "text/plain" } },
    );
    expect(verifyCsrfRequest(wrongContentType).ok).toBe(false);
  });

  it("enforces bounded login rate limiting with Retry-After", () => {
    let now = 1_000_000;
    const limiter = new LoginRateLimiter({
      maxAttempts: 3,
      windowMs: 60_000,
      maxClients: 2,
      clock: () => now,
    });
    expect(limiter.recordFailure("c1").allowed).toBe(true);
    expect(limiter.recordFailure("c1").allowed).toBe(true);
    const blocked = limiter.recordFailure("c1");
    expect(blocked.allowed).toBe(false);
    expect(blocked.retryAfterSeconds).toBe(60);
    expect(limiter.isLimited("c1").allowed).toBe(false);

    now += 61_000;
    expect(limiter.isLimited("c1").allowed).toBe(true);
  });
});

describe("Stage 3.1 Auth Route Handlers", () => {
  const originalEnv = { ...process.env };

  beforeEach(() => {
    process.env.QUERYMATE_DEMO_PASSCODE = TEST_PASSCODE;
    process.env.QUERYMATE_SESSION_SECRET = TEST_SECRET;
    delete process.env.QUERYMATE_SESSION_SECRET_PREVIOUS;
    delete process.env.API_ACCESS_TOKEN;
    getLoginRateLimiter().reset();
  });

  afterEach(() => {
    process.env = { ...originalEnv };
    getLoginRateLimiter().reset();
  });

  it("handles valid login, session verification, rotation, and logout cleanly", async () => {
    const loginRes = await loginPost(
      makeJsonPost("/api/auth/login", { passcode: TEST_PASSCODE }),
    );
    expect(loginRes.status).toBe(200);
    expect(loginRes.headers.get("cache-control")).toContain("no-store");
    const setCookie = loginRes.headers.get("set-cookie") ?? "";
    expect(setCookie).toContain("HttpOnly");
    expect(setCookie).toContain("SameSite=Lax");
    expect(setCookie).toContain("Path=/");
    expect(setCookie).not.toContain(TEST_PASSCODE);
    expect(setCookie).not.toContain(TEST_SECRET);

    const loginJson = (await loginRes.json()) as {
      authenticated: boolean;
      expiresAt: string;
    };
    expect(loginJson.authenticated).toBe(true);
    expect(typeof loginJson.expiresAt).toBe("string");
    expect(JSON.stringify(loginJson)).not.toContain(TEST_PASSCODE);
    expect(JSON.stringify(loginJson)).not.toContain(TEST_SECRET);

    const cookiePair = setCookie.split(";", 1)[0] ?? "";
    const sessionRes = await sessionGet(
      new Request(`${BASE_ORIGIN}/api/auth/session`, {
        headers: { cookie: cookiePair },
      }),
    );
    expect(sessionRes.status).toBe(200);
    expect(sessionRes.headers.get("cache-control")).toContain("no-store");
    const sessionJson = (await sessionRes.json()) as {
      authenticated: boolean;
      expiresAt: string;
    };
    expect(sessionJson.authenticated).toBe(true);
    expect(sessionJson.expiresAt).toBe(loginJson.expiresAt);

    // Second login rotates session token (distinct cookie value / jti)
    const loginRes2 = await loginPost(
      makeJsonPost("/api/auth/login", { passcode: TEST_PASSCODE }),
    );
    const cookiePair2 = (loginRes2.headers.get("set-cookie") ?? "").split(
      ";",
      1,
    )[0];
    expect(cookiePair2).not.toBe(cookiePair);

    // Logout clears cookie
    const logoutRes = await logoutPost(
      makeJsonPost("/api/auth/logout", {}, { headers: { cookie: cookiePair } }),
    );
    expect(logoutRes.status).toBe(200);
    expect(logoutRes.headers.get("set-cookie")).toContain("Max-Age=0");
    expect(await logoutRes.json()).toEqual({ authenticated: false });
  });

  it("rejects wrong passcode, empty/malformed/oversized bodies, CSRF failures, and throttles brute-force", async () => {
    // Wrong passcode -> generic 401
    const badRes = await loginPost(
      makeJsonPost("/api/auth/login", { passcode: "incorrect" }, { ip: "198.51.100.1" }),
    );
    expect(badRes.status).toBe(401);
    const badText = await badRes.text();
    expect(badText).not.toContain("incorrect");
    expect(badText).not.toContain(TEST_PASSCODE);

    // Empty passcode -> 400
    const emptyRes = await loginPost(
      makeJsonPost("/api/auth/login", { passcode: "" }),
    );
    expect(emptyRes.status).toBe(400);

    // Unexpected field -> 400
    const extraRes = await loginPost(
      makeJsonPost("/api/auth/login", { passcode: TEST_PASSCODE, extra: true }),
    );
    expect(extraRes.status).toBe(400);

    // Malformed JSON -> 400
    const badJsonRes = await loginPost(
      makeJsonPost("/api/auth/login", null, { rawBody: "{not-json" }),
    );
    expect(badJsonRes.status).toBe(400);

    // Oversized body (> 4KB) -> 413
    const bigRes = await loginPost(
      makeJsonPost("/api/auth/login", { passcode: "x".repeat(5000) }),
    );
    expect(bigRes.status).toBe(413);

    // CSRF rejection -> 403 on both login and logout
    const csrfLogin = await loginPost(
      makeJsonPost(
        "/api/auth/login",
        { passcode: TEST_PASSCODE },
        { headers: { origin: "https://attacker.example.com" } },
      ),
    );
    expect(csrfLogin.status).toBe(403);
    const csrfLogout = await logoutPost(
      makeJsonPost(
        "/api/auth/logout",
        {},
        { headers: { [CSRF_HEADER_NAME]: "" } },
      ),
    );
    expect(csrfLogout.status).toBe(403);

    // Brute-force throttling (5th failed attempt triggers 429 + Retry-After)
    const ip = "198.51.100.77";
    let lastStatus = 0;
    let retryAfter: string | null = null;
    for (let i = 0; i < 5; i += 1) {
      const res = await loginPost(
        makeJsonPost("/api/auth/login", { passcode: "wrong-guess" }, { ip }),
      );
      lastStatus = res.status;
      retryAfter = res.headers.get("Retry-After");
    }
    expect(lastStatus).toBe(429);
    expect(Number(retryAfter)).toBeGreaterThan(0);
  });

  it("fails closed with generic 503 / authenticated:false when auth env vars are missing", async () => {
    delete process.env.QUERYMATE_DEMO_PASSCODE;
    delete process.env.QUERYMATE_SESSION_SECRET;

    const loginRes = await loginPost(
      makeJsonPost("/api/auth/login", { passcode: TEST_PASSCODE }),
    );
    expect(loginRes.status).toBe(503);
    const text = await loginRes.text();
    expect(text).not.toContain("QUERYMATE_DEMO_PASSCODE");
    expect(text).not.toContain("QUERYMATE_SESSION_SECRET");

    const sessionRes = await sessionGet(
      new Request(`${BASE_ORIGIN}/api/auth/session`),
    );
    expect(sessionRes.status).toBe(200);
    expect(await sessionRes.json()).toEqual({ authenticated: false });
  });
});
