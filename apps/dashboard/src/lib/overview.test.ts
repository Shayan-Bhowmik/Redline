import { describe, expect, it } from "vitest";

import type { Schemas } from "@/lib/api/client";

import { timeAgo } from "./format";
import { keyNumbers, latestReviews } from "./overview";
import { severityCounts } from "./severity";

const review = (id: number, created_at: string): Schemas["ReviewOut"] => ({
  id,
  repository_id: 1,
  pr_number: id,
  head_sha: "a".repeat(40),
  run: 1,
  status: "posted",
  counts: {},
  duration_ms: null,
  github_review_id: null,
  created_at,
});

describe("latestReviews", () => {
  it("merges repositories newest first and keeps five", () => {
    const a = [review(1, "2026-12-15T10:00:00Z"), review(2, "2026-12-14T10:00:00Z"), review(3, "2026-12-13T10:00:00Z")];
    const b = [review(4, "2026-12-15T11:00:00Z"), review(5, "2026-12-12T10:00:00Z"), review(6, "2026-12-11T10:00:00Z")];
    expect(latestReviews([a, b]).map((r) => r.id)).toEqual([4, 1, 2, 3, 5]);
  });

  it("compares times, not strings (fractional seconds have varying length)", () => {
    const later = review(1, "2026-12-15T10:00:00.5Z");
    const earlier = review(2, "2026-12-15T10:00:00Z");
    expect(latestReviews([[earlier], [later]]).map((r) => r.id)).toEqual([1, 2]);
  });

  it("breaks ties by the higher ID", () => {
    const t = "2026-12-15T10:00:00Z";
    expect(latestReviews([[review(7, t)], [review(9, t)]]).map((r) => r.id)).toEqual([9, 7]);
  });

  it("is empty without reviews", () => expect(latestReviews([[], []])).toEqual([]));
});

describe("keyNumbers", () => {
  it("sums findings and counts switched-on repositories", () => {
    const usage = { reviews: 4, findings_by_severity: { critical: 2, high: 3, low: 1 } } as unknown as Schemas["Usage"];
    const repos = [{ enabled: true }, { enabled: false }, { enabled: true }] as Schemas["RepositoryOut"][];
    expect(keyNumbers(usage, repos)).toEqual({ reviews: 4, findings: 6, critical: 2, enabled: 2, repos: 3 });
  });

  it("is zero for an empty week", () => {
    const usage = { reviews: 0, findings_by_severity: {} } as unknown as Schemas["Usage"];
    expect(keyNumbers(usage, [])).toEqual({ reviews: 0, findings: 0, critical: 0, enabled: 0, repos: 0 });
  });
});

describe("severityCounts", () => {
  it("lists non-zero counts, most severe first", () => {
    expect(severityCounts({ low: 1, critical: 2, medium: 0, info: 3 })).toEqual([
      ["critical", 2],
      ["low", 1],
      ["info", 3],
    ]);
  });
});

describe("timeAgo", () => {
  const now = Date.parse("2026-12-15T12:00:00Z");
  it.each([
    ["2026-12-15T11:59:30Z", "just now"],
    ["2026-12-15T11:56:00Z", "4 minutes ago"],
    ["2026-12-15T09:00:00Z", "3 hours ago"],
    ["2026-12-14T12:00:00Z", "yesterday"],
    ["2026-12-01T12:00:00Z", "2 weeks ago"],
  ])("%s -> %s", (iso, expected) => expect(timeAgo(iso, now)).toBe(expected));
});
