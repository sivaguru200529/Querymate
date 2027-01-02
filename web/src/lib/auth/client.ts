export interface SessionStatusResponse {
  readonly authenticated: boolean;
  readonly expiresAt?: string;
}

export interface AuthActionError {
  readonly code: string;
  readonly message: string;
  readonly status: number;
  readonly retryAfterSeconds?: number;
}

export type AuthActionResult =
  | { readonly ok: true; readonly data: SessionStatusResponse }
  | { readonly ok: false; readonly error: AuthActionError };

export const CSRF_HEADER_NAME = "X-QueryMate-Requested-With";
export const CSRF_HEADER_VALUE = "1";

function parseRetryAfter(headerValue: string | null): number | undefined {
  if (!headerValue || !/^\d+$/.test(headerValue.trim())) {
    return undefined;
  }
  const seconds = Number(headerValue.trim());
  return Number.isFinite(seconds) && seconds > 0 ? seconds : undefined;
}

async function parseErrorPayload(response: Response): Promise<AuthActionError> {
  const retryAfterSeconds = parseRetryAfter(response.headers.get("Retry-After"));
  try {
    const json = (await response.json()) as {
      error?: { code?: unknown; message?: unknown };
    };
    const code =
      typeof json?.error?.code === "string"
        ? json.error.code
        : "AUTH_ERROR";
    const message =
      typeof json?.error?.message === "string"
        ? json.error.message
        : "Authentication request failed. Please try again.";
    return {
      code,
      message,
      status: response.status,
      retryAfterSeconds,
    };
  } catch {
    return {
      code: "AUTH_ERROR",
      message: "Authentication request failed. Please try again.",
      status: response.status,
      retryAfterSeconds,
    };
  }
}

export async function fetchSessionStatus(): Promise<SessionStatusResponse> {
  const response = await fetch("/api/auth/session", {
    method: "GET",
    credentials: "same-origin",
    cache: "no-store",
  });
  if (!response.ok) {
    return { authenticated: false };
  }
  const data = (await response.json()) as SessionStatusResponse;
  return {
    authenticated: data.authenticated === true,
    expiresAt: typeof data.expiresAt === "string" ? data.expiresAt : undefined,
  };
}

export async function submitPasscodeLogin(
  passcode: string,
): Promise<AuthActionResult> {
  try {
    const response = await fetch("/api/auth/login", {
      method: "POST",
      credentials: "same-origin",
      cache: "no-store",
      headers: {
        "Content-Type": "application/json",
        [CSRF_HEADER_NAME]: CSRF_HEADER_VALUE,
      },
      body: JSON.stringify({ passcode }),
    });
    if (response.ok) {
      const data = (await response.json()) as SessionStatusResponse;
      return {
        ok: true,
        data: {
          authenticated: data.authenticated === true,
          expiresAt:
            typeof data.expiresAt === "string" ? data.expiresAt : undefined,
        },
      };
    }
    return { ok: false, error: await parseErrorPayload(response) };
  } catch {
    return {
      ok: false,
      error: {
        code: "NETWORK_ERROR",
        message: "Unable to reach the server. Please try again.",
        status: 0,
      },
    };
  }
}

export async function submitLogout(): Promise<AuthActionResult> {
  try {
    const response = await fetch("/api/auth/logout", {
      method: "POST",
      credentials: "same-origin",
      cache: "no-store",
      headers: {
        "Content-Type": "application/json",
        [CSRF_HEADER_NAME]: CSRF_HEADER_VALUE,
      },
      body: JSON.stringify({}),
    });
    if (response.ok) {
      return { ok: true, data: { authenticated: false } };
    }
    return { ok: false, error: await parseErrorPayload(response) };
  } catch {
    return {
      ok: false,
      error: {
        code: "NETWORK_ERROR",
        message: "Unable to reach the server. Please try again.",
        status: 0,
      },
    };
  }
}
