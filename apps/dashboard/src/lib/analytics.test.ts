import { describe, expect, it } from "vitest";

import type { Schemas } from "@/lib/api/client";

import { dayLabel, describeDays, findingsPerDay, reviewsPerDay, topRules } from "./analytics";

const usage: Schemas["Usage"] = {
  start: "2026-12-14",
  end: "2026-12-16",
  days: [
    { day: "2026-12-14", reviews: 2, findings_by_severity: { high: 3 }, findings_by_rule: { TF001: 3 } },
    { day: "2026-12-15", reviews: 0, findings_by_severity: {}, findings_by_rule: {} },
    {
      day: "2026-12-16",
      reviews: 5,
      findings_by_severity: { critical: 1, high: 1, info: 2 },
      findings_by_rule: { SEC001: 1, TF001: 1, PY001: 2 },
    },
  ],
  reviews: 7,
  findings_by_severity: { critical: 1, high: 4, info: 2 },
  findings_by_rule: { TF001: 4, SEC001: 1, PY001: 2, GHA003: 1, GHA001: 0 },
};
const rules = [
  { id: "TF001", title: "Open security group", severity: "high", file_type: "terraform", on_by_default: true },
  { id: "SEC001", title: "AWS access key", severity: "critical", file_type: "any", on_by_default: true },
] as Schemas["RuleOut"][];

describe("analytics", () => {
  it("labels API days as UTC days", () => {
    expect(dayLabel("2026-12-01")).toBe("Dec 1");
  });

  it("charts every day the API sent, with its counts", () => {
    expect(reviewsPerDay(usage).map((d) => [d.label, d.count])).toEqual([
      ["Dec 14", 2],
      ["Dec 15", 0],
      ["Dec 16", 5],
    ]);
  });

  it("findings per severity add up to the API's totals", () => {
    const series = findingsPerDay(usage);
    expect(series.map((s) => s.severity)).toEqual(["critical", "high", "medium", "low", "info"]);
    for (const s of series) expect(s.total).toBe(usage.findings_by_severity[s.severity] ?? 0);
    expect(series[1].days.map((d) => d.count)).toEqual([3, 0, 1]);
  });

  it("ranks rules by count, then ID, with titles; drops zeros; caps the list", () => {
    expect(topRules(usage, rules)).toEqual([
      { id: "TF001", title: "Open security group", count: 4 },
      { id: "PY001", title: "PY001", count: 2 },
      { id: "GHA003", title: "GHA003", count: 1 }, // ties by ID
      { id: "SEC001", title: "AWS access key", count: 1 },
    ]);
    expect(topRules(usage, rules, 1)).toHaveLength(1);
  });

  it("describes a chart in one sentence", () => {
    expect(describeDays("Reviews per day", reviewsPerDay(usage))).toBe(
      "Reviews per day, Dec 14 to Dec 16: 7 in total, most on Dec 16 (5).",
    );
    expect(describeDays("Reviews per day", [])).toBe("Reviews per day: none in this period.");
  });
});
