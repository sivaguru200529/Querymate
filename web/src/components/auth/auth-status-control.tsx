"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { LogIn, LogOut } from "lucide-react";

import { useAuth } from "@/components/auth/auth-provider";
import { Button } from "@/components/ui";

export function AuthStatusControl() {
  const router = useRouter();
  const { status, signOut } = useAuth();
  const [signingOut, setSigningOut] = useState(false);

  if (status === "authenticated") {
    return (
      <Button
        variant="outline"
        size="sm"
        isLoading={signingOut}
        aria-label="Sign out"
        className="min-h-11 min-w-11 sm:min-h-9 sm:min-w-0"
        onClick={async () => {
          setSigningOut(true);
          const ok = await signOut();
          setSigningOut(false);
          if (ok) {
            router.replace("/login");
            router.refresh();
          }
        }}
      >
        <LogOut className="h-4 w-4 sm:h-3.5 sm:w-3.5" aria-hidden="true" />
        <span className="hidden sm:inline">Sign out</span>
      </Button>
    );
  }

  if (status === "loading") {
    return null;
  }

  return (
    <Link
      href="/login"
      className="inline-flex min-h-11 shrink-0 items-center justify-center gap-1.5 rounded-lg border border-border bg-elevated px-3 text-xs font-medium whitespace-nowrap text-foreground transition-colors hover:border-border-strong hover:bg-surface-muted sm:min-h-9"
    >
      <LogIn className="h-3.5 w-3.5 text-accent" aria-hidden="true" />
      <span>Sign in</span>
    </Link>
  );
}
