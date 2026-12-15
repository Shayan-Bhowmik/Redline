"use client";
import { Settings2 } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { EmptyState, ErrorState, Loading, Skeleton } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { buttonVariants } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { api, type Schemas } from "@/lib/api/client";
import { errorMessage } from "@/lib/api/errors";
import { toast } from "@/lib/toast";
import { must, useLoad } from "@/lib/use-load";

type Repo = Schemas["RepositoryOut"];

async function loadRepos(): Promise<Repo[]> {
  return must(await api().GET("/repos"));
}

/** Switch Redline on or off for one repository. The API takes on/off together with the settings,
 * so the current settings are read first and sent back unchanged. */
async function setEnabled(repo: Repo, enabled: boolean): Promise<void> {
  const client = api();
  const path = { params: { path: { repo_id: repo.id } } };
  const current = must(await client.GET("/repos/{repo_id}/settings", path));
  must(await client.PUT("/repos/{repo_id}/settings", { ...path, body: { enabled, settings: current.settings } }));
}

export default function ReposPage() {
  const repos = useLoad(loadRepos);

  return (
    <>
      <h1 className="title-fade font-display text-[36px]/[40px] tracking-[-0.4px] sm:text-page">Repositories</h1>
      <p className="mt-1.5 mb-7 max-w-[640px] text-muted-foreground">
        Switch Redline on or off for each repository it can see, and choose what it reports. Changes apply from the next review.
      </p>
      {repos.status === "loading" && (
        <Loading>
          <Skeleton className="h-[260px]" />
        </Loading>
      )}
      {repos.status === "error" && <ErrorState message={repos.message} onRetry={repos.retry} />}
      {repos.status === "ready" &&
        (repos.data.length === 0 ? (
          <EmptyState title="No repositories yet">
            Install the Redline GitHub App and choose repositories for it, then sign in again to see them here.
          </EmptyState>
        ) : (
          <RepoList repos={repos.data} />
        ))}
    </>
  );
}

function RepoList({ repos }: { repos: Repo[] }) {
  const [enabled, setEnabledState] = useState<Record<number, boolean>>({});
  const [saving, setSaving] = useState<number | null>(null);

  async function toggle(repo: Repo, on: boolean) {
    if (saving !== null) return; // one change at a time; the switch stays focusable meanwhile
    setSaving(repo.id);
    try {
      await setEnabled(repo, on);
      setEnabledState((state) => ({ ...state, [repo.id]: on }));
      toast("success", `Redline is ${on ? "on" : "off"} for ${repo.full_name}.`);
    } catch (error) {
      toast("error", `Could not switch ${repo.full_name} ${on ? "on" : "off"}. ${errorMessage(error)}`);
    } finally {
      setSaving(null);
    }
  }

  return (
    <ul className="rounded-tile border border-white/5 bg-card px-5 sm:px-6">
      {repos.map((repo) => {
        const on = enabled[repo.id] ?? repo.enabled;
        const label = `Review pull requests in ${repo.full_name}`;
        return (
          <li key={repo.id} className="flex flex-wrap items-center gap-x-4 gap-y-3 border-t border-border py-4 first:border-t-0">
            <div className="min-w-0 flex-1 basis-[220px]">
              <div className="truncate font-medium">{repo.full_name}</div>
              <div className="mt-1 flex flex-wrap items-center gap-2 text-sm text-faint">
                {on ? "On" : "Off"}
                {!repo.can_admin && <Badge variant="low">Read only</Badge>}
              </div>
            </div>
            <div className="flex items-center gap-5">
              <Switch
                checked={on}
                aria-label={label}
                title={repo.can_admin ? label : "Only repository admins on GitHub can change this"}
                disabled={!repo.can_admin}
                aria-busy={saving === repo.id || undefined}
                onCheckedChange={(value) => toggle(repo, value)}
              />
              <Link
                href={`/app/repos/settings/?id=${repo.id}`}
                aria-label={`Settings for ${repo.full_name}`}
                className={buttonVariants({ variant: "outline", size: "sm" })}
              >
                <Settings2 aria-hidden />
                Settings
              </Link>
            </div>
          </li>
        );
      })}
    </ul>
  );
}
