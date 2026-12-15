"use client";
import { useWaking } from "@/lib/hooks";

// FR-29: a clear "waking the server" state instead of an error while the free backend starts.
export function WakingBanner() {
  const waking = useWaking();
  return (
    <div role="status" aria-live="polite" className="pointer-events-none fixed inset-x-0 bottom-6 z-50 flex justify-center px-4">
      {waking && (
        <div className="glass flex items-center gap-3 rounded-pill px-4 py-2.5 text-body shadow-card">
          <span aria-hidden className="size-4 animate-spin rounded-full border-2 border-white/25 border-t-brand" />
          <span>
            Waking the server. <span className="text-muted-foreground">The free backend sleeps when idle and takes about a minute to start.</span>
          </span>
        </div>
      )}
    </div>
  );
}
