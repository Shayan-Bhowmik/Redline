import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { COVERAGE, RULE_COUNT } from "./coverage";

// The landing page copies these numbers; this fails when the backend's rule catalog changes.
const catalog = readFileSync(fileURLToPath(new URL("../../../backend/src/redline/rules.py", import.meta.url)), "utf8");
const ids = [...catalog.matchAll(/^\s+"([A-Z]+)(\d{3})": Rule\(/gm)].map(([, prefix, n]) => `${prefix}${n}`);

describe("landing coverage", () => {
  it("matches the backend rule catalog", () => {
    expect(ids.length).toBeGreaterThan(0);
    for (const { prefix, rules, examples } of COVERAGE) {
      expect(ids.filter((id) => id.replace(/\d+$/, "") === prefix)).toHaveLength(rules);
      for (const example of examples) expect(ids).toContain(example.split(" ")[0]);
    }
    expect(RULE_COUNT).toBe(ids.length);
  });
});
