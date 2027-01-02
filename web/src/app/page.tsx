import {
  Database,
  ShieldCheck,
  Sparkles,
  TerminalSquare,
} from "lucide-react";

import { BackendStatusCard } from "@/components/backend/backend-status-card";
import { FeatureCard } from "@/components/dashboard/feature-card";
import { GettingStarted } from "@/components/dashboard/getting-started";
import { WelcomeSection } from "@/components/dashboard/welcome-section";
import { WorkspacePreview } from "@/components/dashboard/workspace-preview";

const FEATURES = [
  {
    title: "Natural Language to SQL",
    description:
      "Translate plain-English business questions into structured SQL candidates grounded in your actual schema.",
    icon: TerminalSquare,
    statusLabel: "Planned · Stage 3.4",
  },
  {
    title: "PostgreSQL Support",
    description:
      "Purpose-built for PostgreSQL schemas, relationships, data types, and read-only session controls.",
    icon: Database,
    statusLabel: "Connected via BFF",
  },
  {
    title: "Query Explanation",
    description:
      "Review concise, PII-masked AI summaries alongside tabular query results without losing exact decimals.",
    icon: Sparkles,
    statusLabel: "Planned · Stage 4",
  },
  {
    title: "Query Safety",
    description:
      "Backended by SQLGlot AST validation, read-only transactions, row limits, timeouts, and PII redaction.",
    icon: ShieldCheck,
    statusLabel: "Backend Ready",
  },
] as const;

export default function HomePage() {
  return (
    <>
      <WelcomeSection />

      <BackendStatusCard />

      <section aria-labelledby="features-heading" className="flex flex-col gap-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2
            id="features-heading"
            className="text-lg font-semibold tracking-tight text-foreground"
          >
            Platform Capabilities
          </h2>
          <span className="text-xs text-muted">
            Query execution UI arrives in Stage 3.4 / Stage 4
          </span>
        </div>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
          {FEATURES.map((feature) => (
            <FeatureCard
              key={feature.title}
              title={feature.title}
              description={feature.description}
              icon={feature.icon}
              statusLabel={feature.statusLabel}
            />
          ))}
        </div>
      </section>

      <GettingStarted />

      <WorkspacePreview />
    </>
  );
}
