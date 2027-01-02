"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { AlertCircle, ArrowRight, Database, Eye, EyeOff, Lock } from "lucide-react";

import { useAuth } from "@/components/auth/auth-provider";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  IconButton,
  Input,
  Spinner,
} from "@/components/ui";
import { submitPasscodeLogin } from "@/lib/auth/client";
import { getSafeRedirectPath } from "@/lib/auth/redirects";

export function LoginForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const safeNext = getSafeRedirectPath(searchParams.get("next"));
  const { status, markAuthenticated } = useAuth();

  const [passcode, setPasscode] = useState("");
  const [showPasscode, setShowPasscode] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  useEffect(() => {
    if (status === "authenticated") {
      router.replace(safeNext);
    }
  }, [status, safeNext, router]);

  if (status === "loading" || status === "authenticated") {
    return (
      <div className="flex flex-col items-center gap-3 text-sm text-secondary">
        <Spinner size="md" label="Checking session" />
        <span>
          {status === "authenticated"
            ? "Redirecting to workspace..."
            : "Checking session..."}
        </span>
      </div>
    );
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (isSubmitting) {
      return;
    }

    if (!passcode.length) {
      setErrorMessage("Please enter the workspace passcode.");
      return;
    }

    setErrorMessage(null);
    setIsSubmitting(true);

    const result = await submitPasscodeLogin(passcode);
    setIsSubmitting(false);

    if (!result.ok) {
      if (result.error.status === 429 && result.error.retryAfterSeconds) {
        setErrorMessage(
          `Too many failed sign-in attempts. Please wait ${result.error.retryAfterSeconds} seconds and try again.`,
        );
      } else {
        setErrorMessage(result.error.message);
      }
      return;
    }

    setPasscode("");
    markAuthenticated(result.data.expiresAt);
    router.replace(safeNext);
    router.refresh();
  }

  return (
    <div className="w-full max-w-md">
      <div className="mb-6 flex flex-col items-center gap-3 text-center">
        <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-accent-solid text-accent-foreground shadow-[var(--qm-shadow-glow)]">
          <Database className="h-5 w-5" aria-hidden="true" />
        </span>
        <div className="flex flex-col gap-1">
          <h1 className="text-2xl font-semibold tracking-tight text-foreground">
            Sign in to QueryMate
          </h1>
          <p className="text-sm text-secondary">
            Enter the demo workspace passcode to start a secure session.
          </p>
        </div>
      </div>

      <Card className="shadow-[var(--qm-shadow-md)]">
        <CardHeader className="pb-4">
          <div className="flex items-center justify-between gap-2">
            <CardTitle className="flex items-center gap-2">
              <Lock className="h-4 w-4 text-accent" aria-hidden="true" />
              Access Gate
            </CardTitle>
            <Badge variant="accent">Demo Passcode</Badge>
          </div>
          <CardDescription>
            Validated exclusively on the server using an HTTP-only signed
            session cookie.
          </CardDescription>
        </CardHeader>

        <CardContent>
          <form onSubmit={handleSubmit} className="flex flex-col gap-4" noValidate>
            <div className="flex flex-col gap-2">
              <label
                htmlFor="demo-passcode"
                className="text-xs font-medium text-secondary"
              >
                Passcode
              </label>
              <div className="relative flex items-center">
                <Input
                  id="demo-passcode"
                  name="passcode"
                  type={showPasscode ? "text" : "password"}
                  autoComplete="current-password"
                  value={passcode}
                  onChange={(event) => {
                    setPasscode(event.target.value);
                    if (errorMessage) {
                      setErrorMessage(null);
                    }
                  }}
                  placeholder="Enter workspace passcode"
                  disabled={isSubmitting}
                  hasError={Boolean(errorMessage)}
                  aria-describedby={errorMessage ? "login-error" : undefined}
                  className="h-11 pr-12"
                />
                <IconButton
                  aria-label={showPasscode ? "Hide passcode" : "Show passcode"}
                  aria-pressed={showPasscode}
                  onClick={() => setShowPasscode((prev) => !prev)}
                  disabled={isSubmitting}
                  className="absolute right-0.5 h-10 w-10"
                >
                  {showPasscode ? (
                    <EyeOff className="h-4 w-4" aria-hidden="true" />
                  ) : (
                    <Eye className="h-4 w-4" aria-hidden="true" />
                  )}
                </IconButton>
              </div>
            </div>

            {errorMessage ? (
              <div
                id="login-error"
                role="alert"
                className="flex items-start gap-2 rounded-lg border border-error-border bg-error-soft px-3 py-2.5 text-sm text-error"
              >
                <AlertCircle
                  className="mt-0.5 h-4 w-4 shrink-0"
                  aria-hidden="true"
                />
                <span>{errorMessage}</span>
              </div>
            ) : null}

            <Button
              type="submit"
              variant="primary"
              size="lg"
              isLoading={isSubmitting}
              className="min-h-11 w-full"
            >
              {isSubmitting ? "Verifying..." : "Sign in"}
              {!isSubmitting ? (
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              ) : null}
            </Button>
          </form>

          <p className="mt-4 text-center text-xs text-muted">
            Signed stateless session · Maximum lifetime 8 hours
          </p>
        </CardContent>
      </Card>
    </div>
  );
}
