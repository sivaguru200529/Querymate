import type { Metadata } from "next";
import { Suspense } from "react";

import { LoginForm } from "@/components/auth/login-form";
import { Spinner } from "@/components/ui";

export const metadata: Metadata = {
  title: "Sign in — QueryMate",
  description: "Sign in with the QueryMate demo workspace passcode.",
};

export default function LoginPage() {
  return (
    <Suspense
      fallback={
        <div className="flex flex-col items-center gap-3 text-sm text-secondary">
          <Spinner size="md" label="Loading sign in" />
          <span>Loading sign in...</span>
        </div>
      }
    >
      <LoginForm />
    </Suspense>
  );
}
