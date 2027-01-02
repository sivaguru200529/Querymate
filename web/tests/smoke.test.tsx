import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("server-only", () => ({}));

import { Avatar, Button, IconButton, Separator, Spinner } from "@/components/ui";
import {
  ServerEnvError,
  getSafeServerEnvSummary,
  getServerEnv,
} from "@/lib/env.server";
import { cn } from "@/lib/utils";

describe("Foundation & UI Primitive Smoke Tests", () => {
  it("merges Tailwind classes with conflict resolution", () => {
    expect(cn("px-2 py-1", "px-4")).toBe("py-1 px-4");
  });

  it("renders accessible Button loading, Spinner, Avatar, Separator, and IconButton primitives", () => {
    render(
      <>
        <Button isLoading>Submitting</Button>
        <Spinner label="Fetching metadata" />
        <Avatar label="Workspace guest account" initials="WG" />
        <Separator />
        <IconButton aria-label="Test action">X</IconButton>
      </>,
    );
    const button = screen.getByRole("button", { name: /submitting/i });
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute("aria-busy", "true");
    expect(screen.getByText("Fetching metadata")).toBeInTheDocument();
    expect(
      screen.getByRole("img", { name: "Workspace guest account" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("separator")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Test action" }),
    ).toBeInTheDocument();
  });

  it("validates server-only environment variables without leaking secrets", () => {
    expect(() => getServerEnv({})).toThrow(ServerEnvError);
    expect(() =>
      getServerEnv({ QUERYMATE_API_BASE_URL: "https://user:secret@example.com" }),
    ).toThrow(/credentials/i);

    const secretToken = "tok_test_value_1234567890";
    try {
      getServerEnv({
        QUERYMATE_API_BASE_URL: "https://api.example.com",
        API_ACCESS_TOKEN: "short",
      });
    } catch (error) {
      expect(error).toBeInstanceOf(ServerEnvError);
      expect((error as Error).message).not.toContain("short");
    }

    const parsed = getServerEnv({
      QUERYMATE_API_BASE_URL: "https://api.example.com/",
      API_ACCESS_TOKEN: secretToken,
      QUERYMATE_DEMO_PASSCODE: "demo-pass-1234",
    });
    expect(parsed.apiBaseUrl).toBe("https://api.example.com");
    expect(parsed.apiAccessToken).toBe(secretToken);

    const summary = getSafeServerEnvSummary({
      QUERYMATE_API_BASE_URL: "https://api.example.com",
      API_ACCESS_TOKEN: secretToken,
      QUERYMATE_DEMO_PASSCODE: "demo-pass-1234",
    });
    expect(summary).toEqual({
      apiBaseUrlConfigured: true,
      apiAccessTokenConfigured: true,
      demoPasscodeConfigured: true,
      sessionSecretConfigured: false,
      sessionSecretPreviousConfigured: false,
    });
    expect(JSON.stringify(summary)).not.toContain(secretToken);
  });
});
