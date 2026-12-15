export const SEVERITIES = ["critical", "high", "medium", "low", "info"] as const;
export type Severity = (typeof SEVERITIES)[number];

/** Non-zero counts, most severe first. */
export function severityCounts(counts: Record<string, number>): Array<[Severity, number]> {
  return SEVERITIES.filter((s) => (counts[s] ?? 0) > 0).map((s) => [s, counts[s]]);
}

export const total = (counts: Record<string, number>) => Object.values(counts).reduce((a, b) => a + b, 0);
