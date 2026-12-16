import type { Schemas } from "@/lib/api/client";
import { SEVERITIES, type Severity } from "@/lib/severity";

type Usage = Schemas["Usage"];

export const RANGES = { "7d": "7 days", "30d": "30 days" } as const;
export type Range = keyof typeof RANGES;
export const TOP_RULES = 10;

const dayFormat = new Intl.DateTimeFormat("en", { month: "short", day: "numeric", timeZone: "UTC" });

/** "Dec 9" for an API day ("2026-12-09"), which is a UTC day. */
export const dayLabel = (day: string) => dayFormat.format(new Date(`${day}T00:00:00Z`));

export type DayCount = { day: string; label: string; count: number };

export const reviewsPerDay = (usage: Usage): DayCount[] =>
  usage.days.map((d) => ({ day: d.day, label: dayLabel(d.day), count: d.reviews }));

export type SeveritySeries = { severity: Severity; total: number; days: DayCount[] };

/** One series per severity, most severe first, every day included (zeros too). */
export const findingsPerDay = (usage: Usage): SeveritySeries[] =>
  SEVERITIES.map((severity) => {
    const days = usage.days.map((d) => ({
      day: d.day,
      label: dayLabel(d.day),
      count: d.findings_by_severity[severity] ?? 0,
    }));
    return { severity, total: days.reduce((sum, d) => sum + d.count, 0), days };
  });

export type RuleCount = { id: string; title: string; count: number };

/** The most frequent rules, most first, ties by ID; a rule the API no longer lists keeps its ID. */
export function topRules(usage: Usage, rules: Schemas["RuleOut"][], limit = TOP_RULES): RuleCount[] {
  const titles = new Map(rules.map((r) => [r.id, r.title]));
  return Object.entries(usage.findings_by_rule)
    .filter(([, count]) => count > 0)
    .sort(([a, x], [b, y]) => y - x || a.localeCompare(b))
    .slice(0, limit)
    .map(([id, count]) => ({ id, title: titles.get(id) ?? id, count }));
}

/** One sentence for screen readers: the total and the busiest day. */
export function describeDays(what: string, days: DayCount[]): string {
  const total = days.reduce((sum, d) => sum + d.count, 0);
  if (days.length === 0 || total === 0) return `${what}: none in this period.`;
  const peak = days.reduce((best, d) => (d.count > best.count ? d : best));
  return `${what}, ${days[0].label} to ${days.at(-1)!.label}: ${total} in total, most on ${peak.label} (${peak.count}).`;
}
