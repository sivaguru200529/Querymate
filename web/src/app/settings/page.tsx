"use client";

import { useAuth } from "@/components/auth/auth-provider";
import { useBackendHealth } from "@/components/backend/backend-health-provider";
import { ThemeSettingsCard } from "@/components/dashboard/theme-settings-card";
import {
  Badge,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui";

export default function SettingsPage() {
  const { expiresAt } = useAuth();
  const { displayStatus } = useBackendHealth();

  const expiryText = expiresAt
    ? new Date(expiresAt).toLocaleString([], {
        dateStyle: "medium",
        timeStyle: "short",
      })
    : "Active";

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <Badge variant="accent">Authenticated</Badge>
          <Badge variant="neutral">Local Preferences</Badge>
        </div>
        <h1 className="text-2xl font-semibold tracking-tight text-foreground sm:text-3xl">
          Settings
        </h1>
        <p className="max-w-2xl text-sm leading-relaxed text-secondary">
          Manage local workspace appearance and inspect session status. Backend
          credentials, access tokens, and demo passcodes remain strictly
          server-side.
        </p>
      </div>

      <ThemeSettingsCard />

      <Card>
        <CardHeader>
          <CardTitle>Session &amp; Backend Status</CardTitle>
          <CardDescription>
            Stateless HTTP-only cookie session (logout clears the browser
            cookie; a previously copied token remains valid until expiry unless
            signing keys are rotated).
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-wrap items-center gap-2.5">
          <Badge variant="success">Demo Session · {expiryText}</Badge>
          <Badge
            variant={
              displayStatus === "connected"
                ? "success"
                : displayStatus === "degraded" ||
                    displayStatus === "timeout" ||
                    displayStatus === "unavailable"
                  ? "warning"
                  : displayStatus === "loading" || displayStatus === "idle"
                    ? "neutral"
                    : "error"
            }
          >
            Backend: {displayStatus.replaceAll("_", " ")}
          </Badge>
        </CardContent>
      </Card>
    </div>
  );
}
