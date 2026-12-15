import { Badge } from "@/components/ui/badge";
import { severityCounts } from "@/lib/severity";

const LABEL = { critical: "critical", high: "high", medium: "medium", low: "low", info: "info" } as const;

/** A review's state as chips: counts by severity, or pending, failed or clean. Never color alone. */
export function ReviewChips({ status, counts }: { status: string; counts: Record<string, number> }) {
  if (status === "pending") return <Badge variant="low">Pending</Badge>;
  if (status === "failed") return <Badge variant="critical">Failed</Badge>;
  const found = severityCounts(counts);
  if (found.length === 0) return <Badge variant="ok">✓ Clean</Badge>;
  return (
    <span className="flex flex-wrap gap-1.5 sm:justify-end">
      {found.map(([severity, count]) => (
        <Badge key={severity} variant={severity === "info" ? "low" : severity}>
          {severity === "critical" && <span aria-hidden>▲</span>}
          {count} {LABEL[severity]}
        </Badge>
      ))}
    </span>
  );
}
