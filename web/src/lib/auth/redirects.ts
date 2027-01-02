const ALLOWED_PROTECTED_PATHS = new Set<string>([
  "/",
  "/query",
  "/history",
  "/saved",
  "/schema",
  "/tables",
  "/settings",
]);

/**
 * Validate a post-login redirect destination strictly against QueryMate's
 * known internal routes to prevent open redirects and login redirect loops.
 */
export function getSafeRedirectPath(raw: string | null | undefined): string {
  if (!raw || typeof raw !== "string") {
    return "/";
  }
  const trimmed = raw.trim();
  if (!trimmed.startsWith("/") || trimmed.startsWith("//")) {
    return "/";
  }
  if (trimmed.includes("\\") || trimmed.includes("\r") || trimmed.includes("\n")) {
    return "/";
  }
  for (let i = 0; i < trimmed.length; i += 1) {
    const code = trimmed.charCodeAt(i);
    if (code < 32 || code === 127) {
      return "/";
    }
  }
  if (trimmed === "/login" || trimmed.startsWith("/login/") || trimmed.startsWith("/login?")) {
    return "/";
  }

  let parsed: URL;
  try {
    parsed = new URL(trimmed, "https://querymate.local");
  } catch {
    return "/";
  }
  if (parsed.origin !== "https://querymate.local") {
    return "/";
  }
  if (!ALLOWED_PROTECTED_PATHS.has(parsed.pathname)) {
    return "/";
  }
  return `${parsed.pathname}${parsed.search}`;
}

export function buildLoginRedirectUrl(currentPathname: string): string {
  const safeTarget = getSafeRedirectPath(currentPathname);
  if (safeTarget === "/") {
    return "/login";
  }
  return `/login?next=${encodeURIComponent(safeTarget)}`;
}
