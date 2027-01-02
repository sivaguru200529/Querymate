"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";

import { fetchSessionStatus, submitLogout } from "@/lib/auth/client";

export type AuthStatus = "loading" | "authenticated" | "unauthenticated";

interface AuthContextValue {
  readonly status: AuthStatus;
  readonly expiresAt: string | null;
  readonly refreshSession: () => Promise<void>;
  readonly markAuthenticated: (expiresAt?: string) => void;
  readonly markUnauthenticated: () => void;
  readonly signOut: () => Promise<boolean>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthStatus>("loading");
  const [expiresAt, setExpiresAt] = useState<string | null>(null);

  const refreshSession = useCallback(async () => {
    try {
      const result = await fetchSessionStatus();
      if (result.authenticated) {
        setStatus("authenticated");
        setExpiresAt(result.expiresAt ?? null);
      } else {
        setStatus("unauthenticated");
        setExpiresAt(null);
      }
    } catch {
      setStatus("unauthenticated");
      setExpiresAt(null);
    }
  }, []);

  useEffect(() => {
    let active = true;
    fetchSessionStatus()
      .then((result) => {
        if (!active) {
          return;
        }
        if (result.authenticated) {
          setStatus("authenticated");
          setExpiresAt(result.expiresAt ?? null);
        } else {
          setStatus("unauthenticated");
          setExpiresAt(null);
        }
      })
      .catch(() => {
        if (!active) {
          return;
        }
        setStatus("unauthenticated");
        setExpiresAt(null);
      });
    return () => {
      active = false;
    };
  }, []);

  const markAuthenticated = useCallback((nextExpiresAt?: string) => {
    setStatus("authenticated");
    setExpiresAt(nextExpiresAt ?? null);
  }, []);

  const markUnauthenticated = useCallback(() => {
    setStatus("unauthenticated");
    setExpiresAt(null);
  }, []);

  const signOut = useCallback(async (): Promise<boolean> => {
    const result = await submitLogout();
    if (result.ok) {
      setStatus("unauthenticated");
      setExpiresAt(null);
      return true;
    }
    return false;
  }, []);

  return (
    <AuthContext.Provider
      value={{
        status,
        expiresAt,
        refreshSession,
        markAuthenticated,
        markUnauthenticated,
        signOut,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error("useAuth must be used within an AuthProvider.");
  }
  return context;
}
