import { describe, expect, it } from "vitest";

import type { Schemas } from "@/lib/api/client";
import { errorDetails, errorMessage } from "@/lib/api/errors";

import { belowMinimum, checkForm, fromForm, ruleIsOn, setRule, toForm } from "./settings";

const rule = (id: string, severity: Schemas["RuleOut"]["severity"], on_by_default = true): Schemas["RuleOut"] => ({
  id,
  title: id,
  severity,
  file_type: "any",
  on_by_default,
});
const GHA006 = rule("GHA006", "low");
const TF006 = rule("TF006", "info", false);

describe("toForm / fromForm", () => {
  it("round-trips stored settings and keeps keys the form does not show", () => {
    const stored = { preset: "strict", min_severity: "high", rules: { GHA006: false }, ignore: ["generated/", "**/*.lock"], required_tags: ["Owner"] };
    const form = toForm({ enabled: false, settings: stored });
    expect(form).toEqual({ enabled: false, preset: "strict", minSeverity: "high", rules: { GHA006: false }, ignore: "generated/\n**/*.lock" });
    expect(fromForm(form, stored)).toEqual({ enabled: false, settings: stored });
  });

  it("leaves defaults out instead of storing them", () => {
    const stored = { preset: "strict", min_severity: "high", rules: { GHA006: false }, ignore: ["x/"] };
    const form = { enabled: true, preset: "balanced" as const, minSeverity: "" as const, rules: {}, ignore: " \n  \n" };
    expect(fromForm(form, stored)).toEqual({ enabled: true, settings: {} });
  });

  it("trims ignored paths and drops blank lines", () => {
    const form = { ...toForm({ enabled: true, settings: {} }), ignore: "  generated/ \n\n/docs/\n" };
    expect(fromForm(form, {}).settings.ignore).toEqual(["generated/", "/docs/"]);
  });

  it("starts from defaults for empty settings", () => {
    expect(toForm({ enabled: true, settings: {} })).toEqual({ enabled: true, preset: "balanced", minSeverity: "", rules: {}, ignore: "" });
  });
});

describe("rules", () => {
  it("stores only rules switched away from their default", () => {
    const off = setRule({}, GHA006, false);
    expect(off).toEqual({ GHA006: false });
    expect(setRule(off, GHA006, true)).toEqual({});
    expect(setRule({}, TF006, true)).toEqual({ TF006: true });
    expect(ruleIsOn({}, TF006)).toBe(false);
    expect(ruleIsOn({ TF006: true }, TF006)).toBe(true);
  });

  it("knows when a rule is below the minimum severity", () => {
    const form = toForm({ enabled: true, settings: {} }); // balanced: low and above
    expect(belowMinimum(form, GHA006)).toBe(false);
    expect(belowMinimum(form, TF006)).toBe(true);
    expect(belowMinimum({ ...form, preset: "relaxed" }, GHA006)).toBe(true);
    expect(belowMinimum({ ...form, preset: "relaxed", minSeverity: "low" }, GHA006)).toBe(false);
    expect(belowMinimum({ ...form, preset: "strict" }, TF006)).toBe(false);
  });
});

describe("checkForm", () => {
  const form = toForm({ enabled: true, settings: {} });

  it("accepts good patterns", () => {
    expect(checkForm({ ...form, ignore: "generated/\n/docs/\n**/*.lock" }, {})).toEqual({ ignore: [], form: [] });
  });

  it("flags patterns that can never match, by position", () => {
    const { ignore } = checkForm({ ...form, ignore: "ok/\nsrc\\gen\n./build/" }, {});
    expect(ignore).toHaveLength(2);
    expect(ignore[0]).toMatch(/^Pattern 2 .*not \\/);
    expect(ignore[1]).toMatch(/^Pattern 3 .*leading \.\//);
  });

  it("enforces the API's 64 KB limit", () => {
    const big = Array.from({ length: 700 }, (_, i) => `${i}-${"x".repeat(100)}`).join("\n");
    expect(checkForm({ ...form, ignore: big }, {}).form).toEqual([expect.stringContaining("64 KB")]);
  });
});

describe("API error details", () => {
  it("lists the settings problems the API sent", () => {
    const error = { detail: ["unknown rule `GHA999`", "`preset` must be one of relaxed, balanced, strict"] };
    expect(errorDetails(error)).toEqual(["Unknown rule `GHA999`.", "`preset` must be one of relaxed, balanced, strict."]);
    expect(errorMessage(error)).toBe("Unknown rule `GHA999`. `preset` must be one of relaxed, balanced, strict.");
  });

  it("reads request-validation errors and ignores other shapes", () => {
    expect(errorDetails({ detail: [{ loc: ["body", "enabled"], msg: "Input should be a valid boolean" }] })).toEqual([
      "Input should be a valid boolean.",
    ]);
    expect(errorDetails({ detail: "repository not found" })).toEqual([]);
    expect(errorDetails(new Error("x"))).toEqual([]);
  });
});
