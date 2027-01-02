import { Suspense } from "react";

import { QueryWorkspace } from "@/components/query/query-workspace";
import { Card, CardContent, Spinner } from "@/components/ui";

function QueryWorkspaceFallback() {
  return (
    <Card>
      <CardContent className="flex flex-col items-center gap-3 py-12 text-center">
        <Spinner size="md" label="Loading query workspace" />
        <p className="text-sm text-secondary">Loading query workspace...</p>
      </CardContent>
    </Card>
  );
}

export default function QueryWorkspacePage() {
  return (
    <Suspense fallback={<QueryWorkspaceFallback />}>
      <QueryWorkspace />
    </Suspense>
  );
}
