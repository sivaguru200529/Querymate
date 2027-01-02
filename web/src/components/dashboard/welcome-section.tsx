import Link from "next/link";
import { ArrowRight, GitBranch } from "lucide-react";

import { Badge } from "@/components/ui";

export function WelcomeSection() {
  return (
    <section
      aria-labelledby="welcome-heading"
      className="relative overflow-hidden rounded-2xl border border-border bg-surface p-6 shadow-[var(--qm-shadow-glow)] sm:p-8"
    >
      {/* Restrained ambient highlight matching dark-first developer SaaS aesthetic */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -top-24 -right-24 h-64 w-64 rounded-full bg-accent/10 blur-3xl"
      />

      <div className="relative flex flex-col gap-5">
        <div className="flex flex-wrap items-center gap-2">
          <Badge variant="accent">QueryMate</Badge>
          <Badge variant="success">Authenticated Workspace</Badge>
        </div>

        <div className="flex max-w-2xl flex-col gap-2.5">
          <h1
            id="welcome-heading"
            className="text-2xl font-semibold tracking-tight text-foreground sm:text-4xl"
          >
            Welcome to QueryMate
          </h1>
          <p className="text-sm leading-relaxed text-secondary sm:text-base">
            A modern developer workspace for translating plain-English questions
            into validated, read-only PostgreSQL queries, inspecting masked
            results, and reading clear AI explanations.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3 pt-1">
          <Link
            href="/query"
            className="inline-flex h-11 items-center justify-center gap-2 rounded-lg bg-accent-solid px-5 text-sm font-medium whitespace-nowrap text-accent-foreground shadow-[var(--qm-shadow-sm)] transition-colors duration-150 hover:bg-accent-hover"
          >
            Open Query Workspace
            <ArrowRight className="h-4 w-4" aria-hidden="true" />
          </Link>

          <Link
            href="/schema"
            className="inline-flex h-11 items-center justify-center gap-2 rounded-lg border border-border bg-elevated px-4 text-sm font-medium whitespace-nowrap text-foreground transition-colors duration-150 hover:border-border-strong hover:bg-surface-muted"
          >
            <GitBranch className="h-4 w-4 text-secondary" aria-hidden="true" />
            Database Schema
          </Link>
        </div>
      </div>
    </section>
  );
}
