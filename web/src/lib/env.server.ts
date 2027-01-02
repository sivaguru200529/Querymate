import "server-only";

export class ServerEnvError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "ServerEnvError";
  }
}

export interface ServerEnvConfig {
  readonly apiBaseUrl: string;
  readonly apiAccessToken: string | null;
  readonly demoPasscode: string | null;
  readonly sessionSecret: string | null;
  readonly sessionSecretPrevious: string | null;
}

export interface AuthEnvConfig {
  readonly demoPasscode: string;
  readonly sessionSecret: string;
  readonly sessionSecretPrevious: string | null;
}

type RawEnvSource = Readonly<Record<string, string | undefined>>;

const MIN_API_ACCESS_TOKEN_LENGTH = 16;
const MIN_DEMO_PASSCODE_LENGTH = 8;
const MIN_SESSION_SECRET_LENGTH = 32;

function isPrintableAsciiWithoutWhitespace(value: string): boolean {
  for (let i = 0; i < value.length; i += 1) {
    const code = value.charCodeAt(i);
    if (code <= 32 || code >= 127) {
      return false;
    }
  }
  return true;
}

function validateApiBaseUrl(raw: string | undefined): string {
  const cleaned = (raw ?? "").trim().replace(/\/+$/, "");
  if (!cleaned) {
    throw new ServerEnvError(
      "QUERYMATE_API_BASE_URL is not configured. Set it in web/.env.local or deployment environment variables.",
    );
  }

  let parsed: URL;
  try {
    parsed = new URL(cleaned);
  } catch {
    throw new ServerEnvError(
      "QUERYMATE_API_BASE_URL must be a valid http:// or https:// URL.",
    );
  }

  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    throw new ServerEnvError(
      "QUERYMATE_API_BASE_URL must use the http:// or https:// scheme.",
    );
  }
  if (!parsed.hostname) {
    throw new ServerEnvError("QUERYMATE_API_BASE_URL must include a hostname.");
  }
  if (parsed.username || parsed.password) {
    throw new ServerEnvError(
      "QUERYMATE_API_BASE_URL must not include embedded credentials.",
    );
  }
  if (parsed.search || parsed.hash) {
    throw new ServerEnvError(
      "QUERYMATE_API_BASE_URL must not include query parameters or fragments.",
    );
  }
  if (parsed.pathname !== "/" && parsed.pathname !== "") {
    throw new ServerEnvError(
      "QUERYMATE_API_BASE_URL must be a base origin URL without a path.",
    );
  }

  return `${parsed.protocol}//${parsed.host}`;
}

function validateOptionalApiAccessToken(
  raw: string | undefined,
): string | null {
  const cleaned = (raw ?? "").trim();
  if (!cleaned) {
    return null;
  }
  if (!isPrintableAsciiWithoutWhitespace(cleaned)) {
    throw new ServerEnvError(
      "API_ACCESS_TOKEN must use printable ASCII characters without whitespace.",
    );
  }
  if (cleaned.length < MIN_API_ACCESS_TOKEN_LENGTH) {
    throw new ServerEnvError(
      `API_ACCESS_TOKEN must be at least ${MIN_API_ACCESS_TOKEN_LENGTH} characters long.`,
    );
  }
  return cleaned;
}

function validateOptionalDemoPasscode(raw: string | undefined): string | null {
  const cleaned = (raw ?? "").trim();
  if (!cleaned) {
    return null;
  }
  for (let i = 0; i < cleaned.length; i += 1) {
    const code = cleaned.charCodeAt(i);
    if (code < 32 || code >= 127) {
      throw new ServerEnvError(
        "QUERYMATE_DEMO_PASSCODE must use printable ASCII characters.",
      );
    }
  }
  if (cleaned.length < MIN_DEMO_PASSCODE_LENGTH) {
    throw new ServerEnvError(
      `QUERYMATE_DEMO_PASSCODE must be at least ${MIN_DEMO_PASSCODE_LENGTH} characters long.`,
    );
  }
  return cleaned;
}

function validateOptionalSessionSecret(
  raw: string | undefined,
  varName: "QUERYMATE_SESSION_SECRET" | "QUERYMATE_SESSION_SECRET_PREVIOUS",
): string | null {
  const cleaned = (raw ?? "").trim();
  if (!cleaned) {
    return null;
  }
  if (!isPrintableAsciiWithoutWhitespace(cleaned)) {
    throw new ServerEnvError(
      `${varName} must use printable ASCII characters without whitespace.`,
    );
  }
  if (cleaned.length < MIN_SESSION_SECRET_LENGTH) {
    throw new ServerEnvError(
      `${varName} must be at least ${MIN_SESSION_SECRET_LENGTH} characters long.`,
    );
  }
  return cleaned;
}

function assertDistinctSessionSigningKey(
  sessionSecret: string | null,
  demoPasscode: string | null,
  apiAccessToken: string | null,
): void {
  if (!sessionSecret) {
    return;
  }
  if (
    (demoPasscode && sessionSecret === demoPasscode) ||
    (apiAccessToken && sessionSecret === apiAccessToken)
  ) {
    throw new ServerEnvError(
      "QUERYMATE_SESSION_SECRET must be distinct from other server credentials.",
    );
  }
}

/**
 * Validate and return server-only environment configuration on demand.
 * Never logs or echoes secret values in thrown errors.
 */
export function getServerEnv(
  source: RawEnvSource = process.env,
): ServerEnvConfig {
  const apiBaseUrl = validateApiBaseUrl(source.QUERYMATE_API_BASE_URL);
  const apiAccessToken = validateOptionalApiAccessToken(source.API_ACCESS_TOKEN);
  const demoPasscode = validateOptionalDemoPasscode(
    source.QUERYMATE_DEMO_PASSCODE,
  );
  const sessionSecret = validateOptionalSessionSecret(
    source.QUERYMATE_SESSION_SECRET,
    "QUERYMATE_SESSION_SECRET",
  );
  const sessionSecretPrevious = validateOptionalSessionSecret(
    source.QUERYMATE_SESSION_SECRET_PREVIOUS,
    "QUERYMATE_SESSION_SECRET_PREVIOUS",
  );

  assertDistinctSessionSigningKey(sessionSecret, demoPasscode, apiAccessToken);

  return Object.freeze({
    apiBaseUrl,
    apiAccessToken,
    demoPasscode,
    sessionSecret,
    sessionSecretPrevious,
  });
}

/**
 * Validate and return server-only authentication configuration for /api/auth/*.
 * Does not require QUERYMATE_API_BASE_URL so auth routes remain decoupled.
 * Never return thrown error text directly in public HTTP responses.
 */
export function getAuthEnv(source: RawEnvSource = process.env): AuthEnvConfig {
  const demoPasscode = validateOptionalDemoPasscode(
    source.QUERYMATE_DEMO_PASSCODE,
  );
  const sessionSecret = validateOptionalSessionSecret(
    source.QUERYMATE_SESSION_SECRET,
    "QUERYMATE_SESSION_SECRET",
  );
  const sessionSecretPrevious = validateOptionalSessionSecret(
    source.QUERYMATE_SESSION_SECRET_PREVIOUS,
    "QUERYMATE_SESSION_SECRET_PREVIOUS",
  );
  const apiAccessToken = validateOptionalApiAccessToken(source.API_ACCESS_TOKEN);

  if (!demoPasscode || !sessionSecret) {
    throw new ServerEnvError("Authentication service is not configured.");
  }

  assertDistinctSessionSigningKey(sessionSecret, demoPasscode, apiAccessToken);

  return Object.freeze({
    demoPasscode,
    sessionSecret,
    sessionSecretPrevious,
  });
}

/**
 * Return signing secrets suitable for verifying existing session cookies.
 * Returns an empty array when unconfigured so session checks fail closed.
 */
export function getSessionVerificationSecrets(
  source: RawEnvSource = process.env,
): readonly string[] {
  const secrets: string[] = [];
  const demoPasscode = validateOptionalDemoPasscode(
    source.QUERYMATE_DEMO_PASSCODE,
  );
  const apiAccessToken = validateOptionalApiAccessToken(source.API_ACCESS_TOKEN);
  const current = validateOptionalSessionSecret(
    source.QUERYMATE_SESSION_SECRET,
    "QUERYMATE_SESSION_SECRET",
  );
  const previous = validateOptionalSessionSecret(
    source.QUERYMATE_SESSION_SECRET_PREVIOUS,
    "QUERYMATE_SESSION_SECRET_PREVIOUS",
  );

  assertDistinctSessionSigningKey(current, demoPasscode, apiAccessToken);
  assertDistinctSessionSigningKey(previous, demoPasscode, apiAccessToken);

  if (current) {
    secrets.push(current);
  }
  if (previous && previous !== current) {
    secrets.push(previous);
  }
  return Object.freeze(secrets);
}

/**
 * Return redacted boolean flags safe for server diagnostics without exposing secrets.
 */
export function getSafeServerEnvSummary(
  source: RawEnvSource = process.env,
): {
  readonly apiBaseUrlConfigured: boolean;
  readonly apiAccessTokenConfigured: boolean;
  readonly demoPasscodeConfigured: boolean;
  readonly sessionSecretConfigured: boolean;
  readonly sessionSecretPreviousConfigured: boolean;
} {
  return Object.freeze({
    apiBaseUrlConfigured: Boolean((source.QUERYMATE_API_BASE_URL ?? "").trim()),
    apiAccessTokenConfigured: Boolean((source.API_ACCESS_TOKEN ?? "").trim()),
    demoPasscodeConfigured: Boolean(
      (source.QUERYMATE_DEMO_PASSCODE ?? "").trim(),
    ),
    sessionSecretConfigured: Boolean(
      (source.QUERYMATE_SESSION_SECRET ?? "").trim(),
    ),
    sessionSecretPreviousConfigured: Boolean(
      (source.QUERYMATE_SESSION_SECRET_PREVIOUS ?? "").trim(),
    ),
  });
}
