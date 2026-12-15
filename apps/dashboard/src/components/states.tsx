import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

/** Placeholder blocks while data loads; screen readers hear "Loading". */
export function Skeleton({ className }: { className?: string }) {
  return <div aria-hidden className={cn("animate-pulse rounded-tile bg-surface-2", className)} />;
}

export function Loading({ children }: { children: React.ReactNode }) {
  return (
    <div aria-busy="true">
      <span className="sr-only">Loading</span>
      {children}
    </div>
  );
}

export function ErrorState({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div role="alert" className="rounded-tile border border-border bg-card p-6">
      <p className="mb-4 text-muted-foreground">{message}</p>
      <Button onClick={onRetry}>Try again</Button>
    </div>
  );
}

export function EmptyState({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="rounded-tile border border-dashed border-border p-6 text-center">
      <p className="mb-1 font-medium">{title}</p>
      <p className="text-muted-foreground">{children}</p>
    </div>
  );
}
