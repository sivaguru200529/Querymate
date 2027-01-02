import { Info } from "lucide-react";

export function SharedWorkspaceNotice() {
  return (
    <div
      role="note"
      className="flex items-start gap-2.5 rounded-lg border border-border bg-elevated/50 px-3.5 py-2.5 text-xs leading-relaxed text-secondary"
    >
      <Info
        className="mt-0.5 h-4 w-4 shrink-0 text-accent"
        aria-hidden="true"
      />
      <span>
        Shared demo workspace: saved queries and query history may be visible to
        other users with demo access.
      </span>
    </div>
  );
}
