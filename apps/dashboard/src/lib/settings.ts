// The dashboard's settings form <-> the stored settings (same keys as .redline.yml, checked by
// the API's config.validate). Keys the form does not show (required_tags) are kept as they are.
import type { Schemas } from "@/lib/api/client";
import { SEVERITIES, type Severity } from "@/lib/severity";

export const PRESETS = {
  relaxed: { label: "Relaxed", shows: "medium", note: "Medium and above. For a noisy repository." },
  balanced: { label: "Balanced", shows: "low", note: "Low and above. Every rule that is on by default." },
  strict: { label: "Strict", shows: "info", note: "Everything, including info." },
} as const satisfies Record<string, { label: string; shows: Severity; note: string }>;
export type Preset = keyof typeof PRESETS;
const DEFAULT_PRESET: Preset = "balanced";
export const MAX_SETTINGS_BYTES = 64_000; // the API's limit for the whole body

export type SettingsForm = {
  enabled: boolean;
  preset: Preset;
  minSeverity: Severity | ""; // "": the preset's
  rules: Record<string, boolean>; // only rules switched away from their default
  ignore: string; // one pattern per line
};

type Stored = Record<string, unknown>;

export function toForm(body: Schemas["SettingsBody"]): SettingsForm {
  const s = body.settings as Stored;
  const preset = typeof s.preset === "string" && s.preset in PRESETS ? (s.preset as Preset) : DEFAULT_PRESET;
  const min = SEVERITIES.find((v) => v === s.min_severity) ?? "";
  const rules = s.rules && typeof s.rules === "object" ? (s.rules as Record<string, boolean>) : {};
  const ignore = Array.isArray(s.ignore) ? s.ignore.filter((p) => typeof p === "string").join("\n") : "";
  return { enabled: body.enabled, preset, minSeverity: min, rules: { ...rules }, ignore };
}

export const ignoreLines = (text: string) => text.split("\n").map((line) => line.trim()).filter(Boolean);

/** The body to PUT: defaults left out, other stored keys kept. */
export function fromForm(form: SettingsForm, stored: Stored): Schemas["SettingsBody"] {
  const settings: Stored = { ...stored };
  const set = (key: string, value: unknown, isDefault: boolean) => {
    if (isDefault) delete settings[key];
    else settings[key] = value;
  };
  set("preset", form.preset, form.preset === DEFAULT_PRESET);
  set("min_severity", form.minSeverity, form.minSeverity === "");
  set("rules", form.rules, Object.keys(form.rules).length === 0);
  const ignore = ignoreLines(form.ignore);
  set("ignore", ignore, ignore.length === 0);
  return { enabled: form.enabled, settings };
}

/** Switch a rule; a rule back at its default is dropped from the overrides. */
export function setRule(rules: Record<string, boolean>, rule: Schemas["RuleOut"], on: boolean): Record<string, boolean> {
  const next = { ...rules };
  if (on === rule.on_by_default) delete next[rule.id];
  else next[rule.id] = on;
  return next;
}

export const ruleIsOn = (rules: Record<string, boolean>, rule: Schemas["RuleOut"]) => rules[rule.id] ?? rule.on_by_default;

/** The lowest severity reviews show with these settings. */
export const minimumShown = (form: SettingsForm): Severity => form.minSeverity || PRESETS[form.preset].shows;

/** True when a rule's findings are below the minimum, so it never shows even when on. */
export const belowMinimum = (form: SettingsForm, rule: Schemas["RuleOut"]) =>
  SEVERITIES.indexOf(rule.severity) > SEVERITIES.indexOf(minimumShown(form));

export type FormProblems = { ignore: string[]; form: string[] };

/** Problems the API would accept but that can never work, plus the API's size limit. */
export function checkForm(form: SettingsForm, stored: Stored): FormProblems {
  const ignore: string[] = [];
  ignoreLines(form.ignore).forEach((pattern, i) => {
    if (pattern.includes("\\")) ignore.push(`Pattern ${i + 1} (${pattern}): use / between folders, not \\.`);
    else if (pattern.startsWith("./")) ignore.push(`Pattern ${i + 1} (${pattern}): remove the leading ./ (start with / to anchor it to the root).`);
  });
  const size = new TextEncoder().encode(JSON.stringify(fromForm(form, stored))).length;
  const formProblems = size > MAX_SETTINGS_BYTES ? ["These settings are larger than 64 KB. Remove some ignored paths."] : [];
  return { ignore, form: formProblems };
}
