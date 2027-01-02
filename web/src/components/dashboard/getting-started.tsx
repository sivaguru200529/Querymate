import { Badge, Card, CardContent, CardHeader, CardTitle } from "@/components/ui";

interface OnboardingStep {
  readonly number: string;
  readonly title: string;
  readonly description: string;
  readonly stage: string;
}

const ONBOARDING_STEPS: readonly OnboardingStep[] = [
  {
    number: "01",
    title: "Connect your PostgreSQL database",
    description:
      "Wire the Next.js server-side BFF to the existing FastAPI backend connected to your read-only PostgreSQL role.",
    stage: "Stage 3",
  },
  {
    number: "02",
    title: "Explore your database schema",
    description:
      "Inspect tables, columns, primary keys, foreign keys, and relationships returned by the backend schema endpoint.",
    stage: "Stage 5",
  },
  {
    number: "03",
    title: "Ask your first question",
    description:
      "Submit a natural-language question to review generated SQL, masked tabular results, and an AI explanation.",
    stage: "Stage 4",
  },
] as const;

export function GettingStarted() {
  return (
    <section aria-labelledby="getting-started-heading" className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2
          id="getting-started-heading"
          className="text-lg font-semibold tracking-tight text-foreground"
        >
          Getting Started
        </h2>
        <span className="text-xs text-muted">
          Roadmap steps · none connected yet
        </span>
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        {ONBOARDING_STEPS.map((step) => (
          <Card key={step.number} className="flex h-full flex-col">
            <CardHeader className="pb-3">
              <div className="flex items-center justify-between gap-2">
                <span className="font-mono text-xs font-semibold text-accent">
                  {step.number}
                </span>
                <Badge variant="neutral">{step.stage}</Badge>
              </div>
              <CardTitle className="pt-1">{step.title}</CardTitle>
            </CardHeader>
            <CardContent className="pt-0">
              <p className="text-sm leading-relaxed text-secondary">
                {step.description}
              </p>
            </CardContent>
          </Card>
        ))}
      </div>
    </section>
  );
}
