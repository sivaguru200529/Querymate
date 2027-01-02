import { noStoreJson } from "@/lib/auth/http.server";
import {
  readSessionCookieFromRequest,
  verifySessionToken,
} from "@/lib/auth/session.server";
import { getSessionVerificationSecrets } from "@/lib/env.server";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function GET(request: Request) {
  let secrets: readonly string[];
  try {
    secrets = getSessionVerificationSecrets();
  } catch {
    // Fail closed without disclosing internal configuration details.
    return noStoreJson({ authenticated: false }, { status: 200 });
  }

  if (secrets.length === 0) {
    return noStoreJson({ authenticated: false }, { status: 200 });
  }

  const token = readSessionCookieFromRequest(request);
  const verified = verifySessionToken(token, secrets);
  if (!verified) {
    return noStoreJson({ authenticated: false }, { status: 200 });
  }

  return noStoreJson(
    {
      authenticated: true,
      expiresAt: verified.expiresAt,
    },
    { status: 200 },
  );
}
