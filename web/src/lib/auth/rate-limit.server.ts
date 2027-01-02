import "server-only";

import { createHash } from "node:crypto";
import { isIP } from "node:net";

const DEFAULT_MAX_ATTEMPTS = 5;
const DEFAULT_WINDOW_MS = 15 * 60 * 1000; // 15 minutes
const DEFAULT_MAX_CLIENTS = 1000;

export interface RateLimitDecision {
  readonly allowed: boolean;
  readonly retryAfterSeconds: number;
}

/**
 * Bounded process-local sliding-window rate limiter for login brute-force protection.
 * Note: In multi-instance serverless deployments (e.g., Vercel), this limiter is
 * best-effort per worker instance; pair with platform firewall / Redis for global limits.
 */
export class LoginRateLimiter {
  private readonly maxAttempts: number;
  private readonly windowMs: number;
  private readonly maxClients: number;
  private readonly clock: () => number;
  private readonly buckets = new Map<string, number[]>();

  constructor(options: {
    maxAttempts?: number;
    windowMs?: number;
    maxClients?: number;
    clock?: () => number;
  } = {}) {
    this.maxAttempts = options.maxAttempts ?? DEFAULT_MAX_ATTEMPTS;
    this.windowMs = options.windowMs ?? DEFAULT_WINDOW_MS;
    this.maxClients = options.maxClients ?? DEFAULT_MAX_CLIENTS;
    this.clock = options.clock ?? (() => Date.now());
  }

  private prune(timestamps: number[], cutoff: number): number[] {
    let start = 0;
    while (start < timestamps.length && (timestamps[start] ?? 0) <= cutoff) {
      start += 1;
    }
    return start === 0 ? timestamps : timestamps.slice(start);
  }

  private evictIfFull(cutoff: number): void {
    if (this.buckets.size < this.maxClients) {
      return;
    }
    for (const [key, list] of this.buckets.entries()) {
      const pruned = this.prune(list, cutoff);
      if (pruned.length === 0) {
        this.buckets.delete(key);
      } else {
        this.buckets.set(key, pruned);
      }
    }
    if (this.buckets.size < this.maxClients) {
      return;
    }
    for (const [key, list] of this.buckets.entries()) {
      if (list.length < this.maxAttempts) {
        this.buckets.delete(key);
        if (this.buckets.size < this.maxClients) {
          return;
        }
      }
    }
    const oldestKey = this.buckets.keys().next().value;
    if (oldestKey !== undefined) {
      this.buckets.delete(oldestKey);
    }
  }

  isLimited(clientKey: string): RateLimitDecision {
    const now = this.clock();
    const cutoff = now - this.windowMs;
    const raw = this.buckets.get(clientKey);
    if (!raw) {
      return { allowed: true, retryAfterSeconds: 0 };
    }
    const active = this.prune(raw, cutoff);
    if (active.length === 0) {
      this.buckets.delete(clientKey);
      return { allowed: true, retryAfterSeconds: 0 };
    }
    this.buckets.set(clientKey, active);
    if (active.length >= this.maxAttempts) {
      const oldest = active[0] ?? now;
      const retryAfterSeconds = Math.max(
        1,
        Math.ceil((oldest + this.windowMs - now) / 1000),
      );
      return { allowed: false, retryAfterSeconds };
    }
    return { allowed: true, retryAfterSeconds: 0 };
  }

  recordFailure(clientKey: string): RateLimitDecision {
    const now = this.clock();
    const cutoff = now - this.windowMs;
    let active = this.buckets.get(clientKey);
    if (active) {
      active = this.prune(active, cutoff);
      this.buckets.delete(clientKey);
    } else {
      this.evictIfFull(cutoff);
      active = [];
    }
    active.push(now);
    this.buckets.set(clientKey, active);

    if (active.length >= this.maxAttempts) {
      const oldest = active[0] ?? now;
      const retryAfterSeconds = Math.max(
        1,
        Math.ceil((oldest + this.windowMs - now) / 1000),
      );
      return { allowed: false, retryAfterSeconds };
    }
    return { allowed: true, retryAfterSeconds: 0 };
  }

  reset(clientKey?: string): void {
    if (clientKey === undefined) {
      this.buckets.clear();
      return;
    }
    this.buckets.delete(clientKey);
  }
}

export function extractRateLimitClientKey(request: Request): string {
  const candidates: string[] = [];
  const xff = request.headers.get("x-forwarded-for");
  if (xff) {
    for (const part of xff.split(",")) {
      const trimmed = part.trim();
      if (trimmed) {
        candidates.push(trimmed);
      }
    }
  }
  const rightmost = candidates.length > 0 ? candidates[candidates.length - 1] : null;
  const raw =
    rightmost && isIP(rightmost) !== 0
      ? rightmost.toLowerCase()
      : "unknown-client";
  return createHash("sha256").update(raw, "utf8").digest("hex").slice(0, 24);
}

const globalForRateLimit = globalThis as typeof globalThis & {
  __querymateLoginRateLimiter?: LoginRateLimiter;
};

export function getLoginRateLimiter(): LoginRateLimiter {
  if (!globalForRateLimit.__querymateLoginRateLimiter) {
    globalForRateLimit.__querymateLoginRateLimiter = new LoginRateLimiter();
  }
  return globalForRateLimit.__querymateLoginRateLimiter;
}
