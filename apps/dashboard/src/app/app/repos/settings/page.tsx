"use client";
import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useId, useRef, useState } from "react";

import { ErrorState, Loading, Skeleton } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { api, type Schemas } from "@/lib/api/client";
import { errorDetails, errorMessage } from "@/lib/api/errors";
import {
  belowMinimum,
  checkForm,
  fromForm,
  minimumShown,
  PRESETS,
  ruleIsOn,
  setRule,
  toForm,
  type FormProblems,
  type Preset,
  type SettingsForm,
} from "@/lib/settings";
import { SEVERITIES } from "@/lib/severity";
import { toast } from "@/lib/toast";
import { must, useLoad } from "@/lib/use-load";
import { cn } from "@/lib/utils";

type Loaded = { repo: Schemas["RepositoryOut"]; body: Schemas["SettingsBody"]; rules: Schemas["RuleOut"][] };

const GROUPS: Array<[Schemas["RuleOut"]["file_type"], string]> = [
  ["any", "Secrets (every file)"],
  ["workflow", "GitHub Actions workflows"],
  ["terraform", "Terraform"],
  ["dockerfile", "Dockerfiles"],
  ["python", "Python"],
];
const NO_PROBLEMS: FormProblems = { ignore: [], form: [] };

export default function SettingsPage() {
  return (
    <Suspense fallback={<SettingsSkeleton />}>
      <SettingsRoute />
    </Suspense>
  );
}

function SettingsRoute() {
  const id = Number(useSearchParams().get("id"));
  const loaded = useLoad(
    useCallback(async (): Promise<Loaded> => {
      if (!Number.isInteger(id) || id < 1) throw { detail: "no repository was chosen" };
      const client = api();
      const path = { params: { path: { repo_id: id } } };
      const [repos, body, rules] = await Promise.all([
        client.GET("/repos").then(must),
        client.GET("/repos/{repo_id}/settings", path).then(must),
        client.GET("/rules").then(must),
      ]);
      const repo = repos.find((r) => r.id === id);
      if (!repo) throw { detail: "repository not found" };
      return { repo, body, rules };
    }, [id]),
  );

  return (
    <>
      <Link href="/app/repos/" className="mb-5 inline-flex h-11 items-center gap-2 text-muted-foreground hover:text-foreground">
        <ArrowLeft aria-hidden className="size-4" />
        Repositories
      </Link>
      {loaded.status === "loading" && <SettingsSkeleton />}
      {loaded.status === "error" && (
        <>
          <h1 className="mb-6 font-display text-[36px]/[40px] sm:text-page">Settings</h1>
          <ErrorState message={loaded.message} onRetry={loaded.retry} />
        </>
      )}
      {loaded.status === "ready" && <SettingsEditor key={loaded.data.repo.id} {...loaded.data} />}
    </>
  );
}

function SettingsEditor({ repo, body, rules }: Loaded) {
  const [stored, setStored] = useState(body.settings as Record<string, unknown>);
  const [form, setForm] = useState<SettingsForm>(() => toForm(body));
  const [problems, setProblems] = useState<FormProblems>(NO_PROBLEMS);
  const [saving, setSaving] = useState(false);
  const summary = useRef<HTMLDivElement>(null);
  const ids = { ignore: useId(), ignoreHelp: useId(), ignoreErrors: useId(), preset: useId(), min: useId() };
  const update = (change: Partial<SettingsForm>) => setForm((f) => ({ ...f, ...change }));
  const allProblems = [...problems.form, ...problems.ignore];

  // After problems appear, move focus to their summary so they are read out and visible.
  useEffect(() => {
    if (problems.form.length || problems.ignore.length) summary.current?.focus();
  }, [problems]);

  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (saving) return; // the button stays enabled while saving so keyboard focus is not lost
    const found = checkForm(form, stored);
    if (found.form.length || found.ignore.length) return setProblems(found);
    setProblems(NO_PROBLEMS);
    setSaving(true);
    const next = fromForm(form, stored);
    try {
      must(await api().PUT("/repos/{repo_id}/settings", { params: { path: { repo_id: repo.id } }, body: next }));
      setStored(next.settings as Record<string, unknown>);
      toast("success", `Settings saved for ${repo.full_name}. They apply from the next review.`);
    } catch (error) {
      const details = errorDetails(error);
      if (details.length) setProblems({ ignore: [], form: details });
      else toast("error", `Settings were not saved. ${errorMessage(error)}`);
    } finally {
      setSaving(false);
    }
  }

  return (
    <>
      <h1 className="title-fade font-display text-[30px]/[36px] tracking-[-0.4px] break-words sm:text-page">{repo.full_name}</h1>
      <p className="mt-1.5 mb-7 max-w-[680px] text-muted-foreground">
        A setting in the repository&apos;s <code className="font-mono text-code text-foreground">.redline.yml</code> wins over the same setting here.
      </p>
      {!repo.can_admin && (
        <p className="mb-6 rounded-tile border border-border bg-surface-2 px-5 py-4 text-muted-foreground">
          You can see these settings, but only admins of this repository on GitHub can change them.
        </p>
      )}

      <form onSubmit={save} noValidate>
        {allProblems.length > 0 && (
          <div ref={summary} tabIndex={-1} role="alert" className="mb-6 rounded-tile border border-sev-critical/60 bg-card px-5 py-4">
            <p className="font-medium text-sev-critical">
              {allProblems.length === 1 ? "1 problem" : `${allProblems.length} problems`} to fix before saving:
            </p>
            <ul className="mt-2 list-disc space-y-1 pl-5 text-muted-foreground">
              {allProblems.map((problem) => (
                <li key={problem}>{problem}</li>
              ))}
            </ul>
          </div>
        )}

        <fieldset disabled={!repo.can_admin} className="flex min-w-0 flex-col gap-4.5">
          <Section title="Reviews">
            <div className="flex items-center justify-between gap-4">
              <div>
                <div className="font-medium" id={`${ids.preset}-on`}>Review pull requests</div>
                <p className="text-sm text-faint">When off, Redline skips this repository.</p>
              </div>
              <Switch aria-labelledby={`${ids.preset}-on`} checked={form.enabled} onCheckedChange={(enabled) => update({ enabled })} />
            </div>
          </Section>

          <Section title="Strictness">
            <fieldset>
              <legend className="mb-3 font-medium">Preset</legend>
              <div className="grid gap-3 md:grid-cols-3">
                {(Object.keys(PRESETS) as Preset[]).map((preset) => (
                  <label
                    key={preset}
                    className={cn(
                      "flex cursor-pointer gap-3 rounded-tile border border-border p-4 has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-ring",
                      form.preset === preset && "border-foreground/50 bg-surface-2",
                    )}
                  >
                    <input
                      type="radio"
                      name="preset"
                      value={preset}
                      checked={form.preset === preset}
                      onChange={() => update({ preset })}
                      className="mt-1 size-4 accent-foreground"
                    />
                    <span>
                      <span className="block font-medium">{PRESETS[preset].label}</span>
                      <span className="block text-sm text-faint">{PRESETS[preset].note}</span>
                    </span>
                  </label>
                ))}
              </div>
            </fieldset>
            <div className="mt-5">
              <label htmlFor={ids.min} className="mb-2 block font-medium">
                Minimum severity
              </label>
              <select
                id={ids.min}
                value={form.minSeverity}
                onChange={(e) => update({ minSeverity: e.target.value as SettingsForm["minSeverity"] })}
                className="h-11 w-full max-w-[320px] rounded-btn border border-border bg-surface-2 px-3 text-foreground"
              >
                <option value="">The preset&apos;s ({PRESETS[form.preset].shows} and above)</option>
                {SEVERITIES.map((s) => (
                  <option key={s} value={s}>
                    {s === "info" ? "info (everything)" : `${s} and above`}
                  </option>
                ))}
              </select>
              <p className="mt-2 text-sm text-faint">Overrides the preset. Reviews show findings at {minimumShown(form)} or above.</p>
            </div>
          </Section>

          <Section title="Rules">
            <p className="-mt-1 mb-4 text-sm text-faint">
              Switch single rules on or off. A rule below the minimum severity stays hidden even when it is on.
            </p>
            {GROUPS.map(([type, label]) => {
              const group = rules.filter((r) => r.file_type === type);
              if (group.length === 0) return null;
              return (
                <fieldset key={type} className="mb-5 last:mb-0">
                  <legend className="mb-1 text-sm text-muted-foreground">{label}</legend>
                  <ul>
                    {group.map((rule) => {
                      const labelId = `rule-${rule.id}`;
                      return (
                        <li key={rule.id} className="flex items-center justify-between gap-4 border-t border-border py-3 first:border-t-0">
                          <div className="min-w-0">
                            <div id={labelId}>
                              <span className="mr-2 font-mono text-code text-faint">{rule.id}</span>
                              {rule.title}
                            </div>
                            <div className="mt-1 flex flex-wrap items-center gap-2 text-sm text-faint">
                              <Badge variant={rule.severity === "info" ? "low" : rule.severity}>{rule.severity}</Badge>
                              {!rule.on_by_default && <span>off by default</span>}
                              {belowMinimum(form, rule) && <span>below the minimum, not shown</span>}
                            </div>
                          </div>
                          <Switch
                            aria-labelledby={labelId}
                            checked={ruleIsOn(form.rules, rule)}
                            onCheckedChange={(on) => update({ rules: setRule(form.rules, rule, on) })}
                          />
                        </li>
                      );
                    })}
                  </ul>
                </fieldset>
              );
            })}
          </Section>

          <Section title="Ignored paths">
            <label htmlFor={ids.ignore} className="mb-2 block font-medium">
              Paths Redline skips, one per line
            </label>
            <textarea
              id={ids.ignore}
              value={form.ignore}
              onChange={(e) => update({ ignore: e.target.value })}
              rows={5}
              spellCheck={false}
              placeholder={"generated/\n**/*.lock"}
              aria-invalid={problems.ignore.length > 0 || undefined}
              aria-describedby={cn(ids.ignoreHelp, problems.ignore.length > 0 && ids.ignoreErrors)}
              className="w-full rounded-btn border border-border bg-surface-2 px-3 py-2.5 font-mono text-code text-foreground placeholder:text-faint aria-invalid:border-sev-critical"
            />
            {problems.ignore.length > 0 && (
              <ul id={ids.ignoreErrors} className="mt-2 space-y-1 text-sm text-sev-critical">
                {problems.ignore.map((problem) => (
                  <li key={problem}>{problem}</li>
                ))}
              </ul>
            )}
            <p id={ids.ignoreHelp} className="mt-2 text-sm text-faint">
              <code className="font-mono">*</code> matches inside one folder, <code className="font-mono">**</code> across folders, and a
              trailing <code className="font-mono">/</code> means everything below. Start with <code className="font-mono">/</code> to match
              only at the repository root.
            </p>
          </Section>

          {repo.can_admin && (
            <div className="flex items-center gap-4">
              <Button type="submit" variant="light" aria-disabled={saving || undefined}>
                {saving ? "Saving…" : "Save settings"}
              </Button>
            </div>
          )}
        </fieldset>
      </form>
    </>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="rounded-tile border border-white/5 bg-card p-5 sm:p-6">
      <h2 className="mb-4 font-display text-xl font-medium">{title}</h2>
      {children}
    </section>
  );
}

function SettingsSkeleton() {
  return (
    <Loading>
      <Skeleton className="mb-7 h-12 w-2/3" />
      <div className="flex flex-col gap-4.5">
        <Skeleton className="h-[110px]" />
        <Skeleton className="h-[240px]" />
        <Skeleton className="h-[320px]" />
      </div>
    </Loading>
  );
}
