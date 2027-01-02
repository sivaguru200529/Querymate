import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const replaceMock = vi.fn();
const refreshMock = vi.fn();
let mockNextParam: string | null = null;

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: replaceMock, push: replaceMock, refresh: refreshMock }),
  useSearchParams: () => ({
    get: (key: string) => (key === "next" ? mockNextParam : null),
  }),
}));

import { AuthProvider } from "@/components/auth/auth-provider";
import { AuthStatusControl } from "@/components/auth/auth-status-control";
import { LoginForm } from "@/components/auth/login-form";
import { getSafeRedirectPath } from "@/lib/auth/redirects";

describe("Stage 3.1/3.3 Auth UI & Redirect Safety", () => {
  beforeEach(() => {
    mockNextParam = null;
    replaceMock.mockReset();
    refreshMock.mockReset();
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        json: async () => ({ authenticated: false }),
      }),
    );
  });

  it("rejects open redirects and login loops in getSafeRedirectPath", () => {
    expect(getSafeRedirectPath("/schema")).toBe("/schema");
    expect(getSafeRedirectPath("/tables?foo=1")).toBe("/tables?foo=1");
    expect(getSafeRedirectPath("https://evil.example.com")).toBe("/");
    expect(getSafeRedirectPath("//evil.example.com")).toBe("/");
    expect(getSafeRedirectPath("/\\evil")).toBe("/");
    expect(getSafeRedirectPath("/login")).toBe("/");
    expect(getSafeRedirectPath("/unknown-route")).toBe("/");
  });

  it("redirects authenticated users visiting /login to validated next route", async () => {
    mockNextParam = "/schema";
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        json: async () => ({
          authenticated: true,
          expiresAt: "2026-12-30T20:00:00.000Z",
        }),
      }),
    );

    render(
      <AuthProvider>
        <LoginForm />
      </AuthProvider>,
    );

    await waitFor(() => {
      expect(replaceMock).toHaveBeenCalledWith("/schema");
    });
  });

  it("renders login form, toggles passcode visibility, and validates empty submit", async () => {
    render(
      <AuthProvider>
        <LoginForm />
      </AuthProvider>,
    );

    const input = await screen.findByLabelText("Passcode");
    expect(input).toHaveAttribute("type", "password");

    const toggle = screen.getByRole("button", { name: "Show passcode" });
    fireEvent.click(toggle);
    expect(input).toHaveAttribute("type", "text");
    expect(
      screen.getByRole("button", { name: "Hide passcode" }),
    ).toHaveAttribute("aria-pressed", "true");

    fireEvent.click(screen.getByRole("button", { name: /Sign in/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      /enter the workspace passcode/i,
    );
  });

  it("shows generic 401 error, rate-limit Retry-After message, and redirects safely on success", async () => {
    mockNextParam = "/tables";
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({ authenticated: false }),
      })
      .mockResolvedValueOnce({
        ok: false,
        status: 401,
        headers: new Headers(),
        json: async () => ({
          error: { code: "UNAUTHORIZED", message: "Invalid passcode." },
        }),
      })
      .mockResolvedValueOnce({
        ok: false,
        status: 429,
        headers: new Headers({ "Retry-After": "45" }),
        json: async () => ({
          error: {
            code: "RATE_LIMITED",
            message: "Too many failed sign-in attempts.",
          },
        }),
      })
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        headers: new Headers(),
        json: async () => ({
          authenticated: true,
          expiresAt: "2026-12-30T20:00:00.000Z",
        }),
      });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <AuthProvider>
        <LoginForm />
      </AuthProvider>,
    );

    const input = await screen.findByLabelText("Passcode");
    const submitBtn = screen.getByRole("button", { name: /Sign in/i });

    fireEvent.change(input, { target: { value: "wrong" } });
    fireEvent.click(submitBtn);
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid passcode.");

    fireEvent.click(submitBtn);
    expect(await screen.findByRole("alert")).toHaveTextContent("45 seconds");

    fireEvent.change(input, { target: { value: "valid-passcode" } });
    fireEvent.click(submitBtn);

    await waitFor(() => {
      expect(replaceMock).toHaveBeenCalledWith("/tables");
    });
    expect(refreshMock).toHaveBeenCalled();

    const loginCall = fetchMock.mock.calls[1] as [string, RequestInit];
    expect(loginCall[0]).toBe("/api/auth/login");
    expect(loginCall[1].headers).toMatchObject({
      "Content-Type": "application/json",
      "X-QueryMate-Requested-With": "1",
    });
  });

  it("renders Sign out when authenticated and clears session on logout", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({
          authenticated: true,
          expiresAt: "2026-12-30T20:00:00.000Z",
        }),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({ authenticated: false }),
      });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <AuthProvider>
        <AuthStatusControl />
      </AuthProvider>,
    );

    const signOutBtn = await screen.findByRole("button", { name: /Sign out/i });
    fireEvent.click(signOutBtn);

    await waitFor(() => {
      expect(replaceMock).toHaveBeenCalledWith("/login");
    });
    expect(fetchMock.mock.calls[1]?.[0]).toBe("/api/auth/logout");
  });
});
