import { describe, expect, it } from "vitest";

import { filterQuery, hasFilters, parseFilters } from "./reviews";

const parse = (query: string) => parseFilters(new URLSearchParams(query));

describe("review filters in the URL", () => {
  it("reads every filter", () => {
    expect(parse("repo_id=3&status=failed&severity=high")).toEqual({ repo_id: 3, status: "failed", severity: "high" });
  });

  it("drops values the API would reject", () => {
    expect(parse("repo_id=abc&status=done&severity=urgent")).toEqual({});
    expect(parse("repo_id=0")).toEqual({});
    expect(parse("repo_id=1.5")).toEqual({});
    expect(parse(`repo_id=${2 ** 31}`)).toEqual({});
    expect(parse("repo_id=-2")).toEqual({});
  });

  it("writes only set filters, in a fixed order, and reads them back", () => {
    const filters = { severity: "critical" as const, repo_id: 7 };
    expect(filterQuery(filters)).toBe("repo_id=7&severity=critical");
    expect(parse(filterQuery(filters))).toEqual(filters);
    expect(filterQuery({})).toBe("");
    expect(hasFilters({})).toBe(false);
    expect(hasFilters({ status: "posted" })).toBe(true);
  });
});
