import type { Schemas } from "@/lib/api/client";

type Review = Schemas["ReviewOut"];

// shortcut: the API lists reviews per repository only, so the overview asks each repository for
// its newest few and merges them. Fine for a personal dashboard with a handful of repositories;
// add a cross-repository endpoint if that grows.
export const MAX_REPOS_FOR_LATEST = 20;

/** The newest `count` reviews across repositories, newest first (ties broken by ID). */
export function latestReviews(pages: Review[][], count = 5): Review[] {
  return pages
    .flat()
    .sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at) || b.id - a.id)
    .slice(0, count);
}

export type KeyNumbers = { reviews: number; findings: number; critical: number; enabled: number; repos: number };

export function keyNumbers(usage: Schemas["Usage"], repos: Schemas["RepositoryOut"][]): KeyNumbers {
  const bySeverity = usage.findings_by_severity;
  return {
    reviews: usage.reviews,
    findings: Object.values(bySeverity).reduce((a, b) => a + b, 0),
    critical: bySeverity.critical ?? 0,
    enabled: repos.filter((r) => r.enabled).length,
    repos: repos.length,
  };
}
