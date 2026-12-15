"use client";
import { ReviewChips } from "@/components/severity-chips";
import { EmptyState, ErrorState, Loading, Skeleton } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { api, type Schemas } from "@/lib/api/client";
import { shortSha, timeAgo } from "@/lib/format";
import { keyNumbers, latestReviews, MAX_REPOS_FOR_LATEST } from "@/lib/overview";
import { must, useLoad } from "@/lib/use-load";

type Overview = {
  installations: Schemas["InstallationOut"][];
  repos: Schemas["RepositoryOut"][];
  usage: Schemas["Usage"];
  latest: Schemas["ReviewOut"][];
};

async function loadOverview(): Promise<Overview> {
  const client = api();
  const [installations, repos, usage] = await Promise.all([
    client.GET("/installations").then(must),
    client.GET("/repos").then(must),
    client.GET("/usage", { params: { query: { range: "7d" } } }).then(must),
  ]);
  const pages = await Promise.all(
    repos.slice(0, MAX_REPOS_FOR_LATEST).map((repo) =>
      client
        .GET("/repos/{repo_id}/reviews", { params: { path: { repo_id: repo.id }, query: { limit: 5 } } })
        .then(must)
        .then((page) => page.items),
    ),
  );
  return { installations, repos, usage, latest: latestReviews(pages) };
}

export default function OverviewPage() {
  const overview = useLoad(loadOverview);

  return (
    <>
      <h1 className="title-fade font-display text-[36px]/[40px] tracking-[-0.4px] sm:text-page">Overview</h1>
      <p className="mt-1.5 mb-7 text-muted-foreground">
        {overview.status === "ready"
          ? `Last 7 days across ${overview.data.repos.length} ${overview.data.repos.length === 1 ? "repository" : "repositories"}`
          : "Last 7 days"}
      </p>
      {overview.status === "loading" && <OverviewSkeleton />}
      {overview.status === "error" && <ErrorState message={overview.message} onRetry={overview.retry} />}
      {overview.status === "ready" && <OverviewBody data={overview.data} />}
    </>
  );
}

function OverviewBody({ data }: { data: Overview }) {
  if (data.installations.length === 0) {
    return (
      <EmptyState title="Redline isn't installed yet">
        Install the Redline GitHub App on an account or organization, choose the repositories it may review, then sign in again.
      </EmptyState>
    );
  }
  const numbers = keyNumbers(data.usage, data.repos);
  const repoName = new Map(data.repos.map((r) => [r.id, r.full_name]));

  return (
    <div className="flex flex-col gap-4.5">
      <section aria-label="Key numbers" className="grid grid-cols-2 gap-3 sm:gap-4.5 xl:grid-cols-4">
        <Tile label="Reviews" value={numbers.reviews} note="posted in 7 days" />
        <Tile label="Findings" value={numbers.findings} note="in those reviews" />
        <Tile label="Critical" value={numbers.critical} note="critical findings" />
        <Tile label="Repositories on" value={numbers.enabled} of={numbers.repos} note={`${numbers.repos - numbers.enabled} switched off`} />
      </section>

      <div className="grid grid-cols-[minmax(0,1fr)] gap-4.5 xl:grid-cols-[minmax(0,1.45fr)_minmax(0,1fr)]">
        <section aria-labelledby="latest" className="rounded-tile border border-white/5 bg-card p-5 sm:p-6">
          <h2 id="latest" className="mb-3 font-display text-xl font-medium">Latest reviews</h2>
          {data.latest.length === 0 ? (
            <EmptyState title="No reviews yet">
              Open a pull request that changes Terraform, a workflow, a Dockerfile or Python code in a repository where Redline is on.
            </EmptyState>
          ) : (
            <ul>
              {data.latest.map((review) => (
                <li key={review.id} className="flex flex-col gap-2 border-t border-border py-3 first:border-t-0 sm:flex-row sm:items-center sm:justify-between sm:gap-4">
                  <div className="min-w-0">
                    <div className="truncate font-medium">
                      {repoName.get(review.repository_id) ?? "Repository"} #{review.pr_number}
                    </div>
                    <div className="font-mono text-xs text-faint">
                      {shortSha(review.head_sha)} · {timeAgo(review.created_at)}
                      {review.run > 1 && ` · run ${review.run}`}
                    </div>
                  </div>
                  <ReviewChips status={review.status} counts={review.counts} />
                </li>
              ))}
            </ul>
          )}
        </section>

        <section aria-labelledby="installs" className="rounded-tile border border-white/5 bg-card p-5 sm:p-6">
          <h2 id="installs" className="mb-3 font-display text-xl font-medium">Installations</h2>
          <ul>
            {data.installations.map((installation) => (
              <li key={installation.id} className="flex items-center justify-between gap-4 border-t border-border py-3 first:border-t-0">
                <span className="truncate font-medium">{installation.account_login}</span>
                <InstallationStatus status={installation.status} />
              </li>
            ))}
          </ul>
        </section>
      </div>
    </div>
  );
}

function Tile({ label, value, of, note }: { label: string; value: number; of?: number; note: string }) {
  return (
    <div className="rounded-tile border border-white/5 bg-card p-4 sm:px-6 sm:py-5.5">
      <div className="text-sm text-muted-foreground">{label}</div>
      <div className="mt-2 mb-1 font-display text-[32px]/[38px] sm:text-[40px]/[48px]">
        {value}
        {of !== undefined && <span className="text-[20px] text-faint sm:text-[22px]"> / {of}</span>}
      </div>
      <div className="text-[13px] text-faint">{note}</div>
    </div>
  );
}

function InstallationStatus({ status }: { status: string }) {
  if (status === "active") return <Badge variant="ok">Active</Badge>;
  if (status === "suspended") return <Badge variant="high">Suspended</Badge>;
  return <Badge variant="low">Removed</Badge>;
}

function OverviewSkeleton() {
  return (
    <Loading>
      <div className="grid grid-cols-2 gap-3 sm:gap-4.5 xl:grid-cols-4">
        {[0, 1, 2, 3].map((i) => (
          <Skeleton key={i} className="h-[132px]" />
        ))}
      </div>
      <div className="mt-4.5 grid gap-4.5 xl:grid-cols-[1.45fr_1fr]">
        <Skeleton className="h-[320px]" />
        <Skeleton className="h-[160px]" />
      </div>
    </Loading>
  );
}
