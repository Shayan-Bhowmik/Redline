import { describe, expect, it } from "vitest";

import { prLineUrl, reviewUrl } from "./github";

describe("GitHub links", () => {
  it("links a finding to its line in the pull request's diff", async () => {
    // The anchor github.com uses for README on octocat/Hello-World#6.
    const readme = "2b7814d3fca2e99e56c51b6ff2aa313ea6e9da6424804240aa8ad891fdfe0900";
    expect(await prLineUrl("octocat/Hello-World", 6, "README", 1)).toBe(
      `https://github.com/octocat/Hello-World/pull/6/files#diff-${readme}R1`,
    );
    expect(await prLineUrl("octocat/Hello-World", 6, "README", null)).toBe(
      `https://github.com/octocat/Hello-World/pull/6/files#diff-${readme}`,
    );
  });

  it("links the posted review", () => {
    expect(reviewUrl("org/app", 3, 99)).toBe("https://github.com/org/app/pull/3#pullrequestreview-99");
  });
});
