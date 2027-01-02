"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";

import { useAuth } from "@/components/auth/auth-provider";
import {
  fetchBackendHealth,
  type BffErrorInfo,
} from "@/lib/backend/browser-client";
import type { SanitizedHealthData } from "@/lib/backend/types";

export type HealthDisplayStatus =
  | "idle"
  | "loading"
  | "connected"
  | "degraded"
  | "database_unavailable"
  | "backend_unavailable"
  | "timeout"
  | "unavailable";

export interface BackendHealthState {
  readonly displayStatus: HealthDisplayStatus;
  readonly data: SanitizedHealthData | null;
  readonly error: BffErrorInfo | null;
  readonly lastCheckedAt: string | null;
  readonly refresh: () => Promise<void>;
}

const BackendHealthContext = createContext<BackendHealthState | null>(null);

function deriveFailureStatus(error: BffErrorInfo, data?: SanitizedHealthData): HealthDisplayStatus {
  if (error.status === 503 && data?.outcome === "database_unavailable") {
    return "database_unavailable";
  }
  if (error.status === 504 || error.code === "UPSTREAM_TIMEOUT" || error.code === "CLIENT_TIMEOUT") {
    return "timeout";
  }
  if (error.status === 503 || error.code === "BACKEND_UNAVAILABLE") {
    return "backend_unavailable";
  }
  return "unavailable";
}

export function BackendHealthProvider({ children }: { children: ReactNode }) {
  const { status: authStatus, markUnauthenticated } = useAuth();
  const [displayStatus, setDisplayStatus] = useState<HealthDisplayStatus>("idle");
  const [data, setData] = useState<SanitizedHealthData | null>(null);
  const [error, setError] = useState<BffErrorInfo | null>(null);
  const [lastCheckedAt, setLastCheckedAt] = useState<string | null>(null);

  const applyResult = useCallback(
    (result: Awaited<ReturnType<typeof fetchBackendHealth>>) => {
      const checkedAt = new Date().toISOString();
      if (result.ok) {
        setData(result.data);
        setError(null);
        setLastCheckedAt(checkedAt);
        setDisplayStatus(
          result.data.outcome === "healthy" ? "connected" : "degraded",
        );
        return;
      }

      if (result.error.status === 401) {
        setData(null);
        setError(result.error);
        setDisplayStatus("idle");
        markUnauthenticated();
        return;
      }

      setData(result.data ?? null);
      setError(result.error);
      setLastCheckedAt(checkedAt);
      setDisplayStatus(deriveFailureStatus(result.error, result.data));
    },
    [markUnauthenticated],
  );

  const refresh = useCallback(async () => {
    setDisplayStatus("loading");
    const result = await fetchBackendHealth();
    applyResult(result);
  }, [applyResult]);

  useEffect(() => {
    if (authStatus !== "authenticated") {
      return;
    }
    let active = true;
    fetchBackendHealth()
      .then((result) => {
        if (!active) {
          return;
        }
        applyResult(result);
      })
      .catch(() => {
        if (!active) {
          return;
        }
        setDisplayStatus("backend_unavailable");
        setLastCheckedAt(new Date().toISOString());
      });
    return () => {
      active = false;
    };
  }, [authStatus, applyResult]);

  const effectiveStatus: HealthDisplayStatus =
    authStatus === "authenticated" && displayStatus === "idle"
      ? "loading"
      : displayStatus;

  return (
    <BackendHealthContext.Provider
      value={{
        displayStatus: effectiveStatus,
        data,
        error,
        lastCheckedAt,
        refresh,
      }}
    >
      {children}
    </BackendHealthContext.Provider>
  );
}

export function useBackendHealth(): BackendHealthState {
  const context = useContext(BackendHealthContext);
  if (!context) {
    throw new Error("useBackendHealth must be used within a BackendHealthProvider.");
  }
  return context;
}
