// Review history filters, kept in the page's query string so a filtered view can be shared and
// the browser's Back button restores it. Unknown values are dropped rather than sent to the API.
import { SEVERITIES, type Severity } from "@/lib/severity";

export const STATUSES = ["posted", "pending", "failed"] as const;
export type Status = (typeof STATUSES)[number];
export type Filters = { repo_id?: number; status?: Status; severity?: Severity };

const oneOf = <T extends string>(values: readonly T[], value: string | null): T | undefined =>
  values.find((v) => v === value);

export function parseFilters(params: URLSearchParams): Filters {
  const repo = Number(params.get("repo_id"));
  return {
    repo_id: Number.isInteger(repo) && repo >= 1 && repo < 2 ** 31 ? repo : undefined,
    status: oneOf(STATUSES, params.get("status")),
    severity: oneOf(SEVERITIES, params.get("severity")),
  };
}

/** "repo_id=3&severity=high": set filters only, in a fixed order. */
export function filterQuery(filters: Filters): string {
  const params = new URLSearchParams();
  for (const key of ["repo_id", "status", "severity"] as const) {
    if (filters[key] !== undefined) params.set(key, String(filters[key]));
  }
  return params.toString();
}

export const hasFilters = (filters: Filters) => filterQuery(filters) !== "";
