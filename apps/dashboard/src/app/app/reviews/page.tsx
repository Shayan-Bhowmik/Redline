"use client";
import { ExternalLink } from "lucide-react";
import { usePathname, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useId, useRef, useState } from "react";

import { ReviewChips } from "@/components/severity-chips";
import { EmptyState, ErrorState, Loading, Skeleton } from "@/components/states";
import { Button } from "@/components/ui/button";
import { api, type Schemas } from "@/lib/api/client";
import { errorMessage } from "@/lib/api/errors";
import { shortSha, timeAgo } from "@/lib/format";
import { filterQuery, hasFilters, parseFilters, STATUSES, type Filters } from "@/lib/reviews";
import { SEVERITIES } from "@/lib/severity";
import { must, useLoad } from "@/lib/use-load";

type Repo = Schemas["RepositoryOut"];
type Review = Schemas["ReviewOut"];
const PAGE_SIZE = 20;

export default function ReviewsPage() {
  return (
    <>
      <h1 className="title-fade font-display text-[36px]/[40px] tracking-[-0.4px] sm:text-page">Reviews</h1>
      <p className="mt-1.5 mb-7 text-muted-foreground">Every review Redline posted or tried to post, newest first.</p>
      <Suspense fallback={<TableSkeleton />}>
        <ReviewHistory />
      </Suspense>
    </>
  );
}

function ReviewHistory() {
  const params = useSearchParams();
  const pathname = usePathname();
  // State is the source of truth: the URL updates a moment later, so reading filters back from
  // it would let a second quick change overwrite the first. The URL is read once, on opening.
  const [filters, setFilterState] = useState(() => parseFilters(params));
  const query = filterQuery(filters);
  const repos = useLoad(useCallback(async () => must(await api().GET("/repos")), []));
  const firstFilter = useRef<HTMLSelectElement>(null);

  // The browser's replaceState, not router.replace: Next.js supports it and fetches nothing, while
  // router.replace re-requests the page's data file, which the static export names differently
  // (404, then an empty page). Replace, not push: a filter change is not a new history entry.
  const setFilters = (next: Filters) => {
    setFilterState(next);
    const q = filterQuery(next);
    window.history.replaceState(null, "", q ? `${pathname}?${q}` : pathname);
  };

  if (repos.status === "loading") return <TableSkeleton />;
  if (repos.status === "error") return <ErrorState message={repos.message} onRetry={repos.retry} />;
  return (
    <>
      <FilterBar repos={repos.data} filters={filters} onChange={setFilters} firstRef={firstFilter} />
      {/* A new key on every filter change starts the list again from the first page. */}
      <Results key={query} repos={repos.data} filters={filters} onClear={() => {
          setFilters({});
          firstFilter.current?.focus(); // the button that had focus is gone with the empty state
        }}
      />
    </>
  );
}

type FilterBarProps = {
  repos: Repo[];
  filters: Filters;
  onChange: (f: Filters) => void;
  firstRef: React.Ref<HTMLSelectElement>;
};

function FilterBar({ repos, filters, onChange, firstRef }: FilterBarProps) {
  const id = useId();
  const select = "h-11 w-full rounded-btn border border-border bg-surface-2 px-3 text-foreground";
  const set = (change: Partial<Filters>) => onChange({ ...filters, ...change });
  return (
    <form role="search" aria-label="Filter reviews" onSubmit={(e) => e.preventDefault()} className="mb-4.5 grid gap-3 sm:grid-cols-3 lg:max-w-[880px]">
      <div>
        <label htmlFor={`${id}-repo`} className="mb-1.5 block text-sm text-muted-foreground">Repository</label>
        <select ref={firstRef} id={`${id}-repo`} className={select} value={filters.repo_id ?? ""} onChange={(e) => set({ repo_id: e.target.value ? Number(e.target.value) : undefined })}>
          <option value="">All repositories</option>
          {repos.map((r) => (
            <option key={r.id} value={r.id}>{r.full_name}</option>
          ))}
        </select>
      </div>
      <div>
        <label htmlFor={`${id}-status`} className="mb-1.5 block text-sm text-muted-foreground">Status</label>
        <select id={`${id}-status`} className={select} value={filters.status ?? ""} onChange={(e) => set({ status: STATUSES.find((s) => s === e.target.value) })}>
          <option value="">Any status</option>
          {STATUSES.map((s) => (
            <option key={s} value={s}>{s}</option>
          ))}
        </select>
      </div>
      <div>
        <label htmlFor={`${id}-severity`} className="mb-1.5 block text-sm text-muted-foreground">Has findings of</label>
        <select id={`${id}-severity`} className={select} value={filters.severity ?? ""} onChange={(e) => set({ severity: SEVERITIES.find((s) => s === e.target.value) })}>
          <option value="">Any severity</option>
          {SEVERITIES.map((s) => (
            <option key={s} value={s}>{s}</option>
          ))}
        </select>
      </div>
    </form>
  );
}

function Results({ repos, filters, onClear }: { repos: Repo[]; filters: Filters; onClear: () => void }) {
  const first = useLoad(
    useCallback(
      async () => must(await api().GET("/reviews", { params: { query: { ...filters, limit: PAGE_SIZE } } })),
      // The parent gives this component a new key when the filters change.
      // eslint-disable-next-line react-hooks/exhaustive-deps
      [],
    ),
  );
  const [more, setMore] = useState<{ items: Review[]; cursor: string | null } | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreError, setMoreError] = useState<string | null>(null);
  // After "Load more", focus the first new review: the button may be gone (last page), and the
  // new rows are where a keyboard user wants to continue.
  const [focusRow, setFocusRow] = useState<number | null>(null);
  const body = useRef<HTMLTableSectionElement>(null);
  useEffect(() => {
    if (focusRow !== null) body.current?.querySelectorAll("a")[focusRow]?.focus();
  }, [focusRow]);

  if (first.status === "loading") return <TableSkeleton />;
  if (first.status === "error") return <ErrorState message={first.message} onRetry={first.retry} />;

  const items = [...first.data.items, ...(more?.items ?? [])];
  const cursor = more ? more.cursor : first.data.next_cursor;
  const names = new Map(repos.map((r) => [r.id, r.full_name]));

  async function loadMore() {
    if (!cursor || loadingMore) return;
    setLoadingMore(true);
    setMoreError(null);
    try {
      const page = must(await api().GET("/reviews", { params: { query: { ...filters, limit: PAGE_SIZE, cursor } } }));
      setMore((m) => ({ items: [...(m?.items ?? []), ...page.items], cursor: page.next_cursor }));
      if (page.items.length) setFocusRow(items.length);
    } catch (error) {
      setMoreError(errorMessage(error));
    } finally {
      setLoadingMore(false);
    }
  }

  if (items.length === 0) {
    return hasFilters(filters) ? (
      <EmptyState title="No reviews match these filters">
        Try another repository, status or severity.{" "}
        <button type="button" onClick={onClear} className="underline underline-offset-4 hover:text-foreground">
          Clear all filters
        </button>
      </EmptyState>
    ) : (
      <EmptyState title="No reviews yet">
        Open a pull request that changes Terraform, a workflow, a Dockerfile or Python code in a repository where Redline is on.
      </EmptyState>
    );
  }

  return (
    <>
      <div className="rounded-tile border border-white/5 bg-card px-5 sm:px-6">
        <table className="w-full table-fixed border-collapse text-left">
          <caption className="sr-only">Reviews, newest first</caption>
          <thead className="text-sm text-muted-foreground">
            <tr>
              <th scope="col" className="py-3.5 pr-4 font-normal">Pull request</th>
              <th scope="col" className="hidden w-[150px] py-3.5 pr-4 font-normal md:table-cell">When</th>
              <th scope="col" className="w-[38%] py-3.5 text-right font-normal sm:w-[40%]">Result</th>
            </tr>
          </thead>
          <tbody ref={body}>
            {items.map((review) => {
              const name = names.get(review.repository_id) ?? "Repository";
              return (
                <tr key={review.id} className="border-t border-border align-top">
                  <td className="py-3.5 pr-4">
                    {/* The review detail page comes with P5-07; until then the PR opens on GitHub. */}
                    <a
                      href={`https://github.com/${name}/pull/${review.pr_number}`}
                      target="_blank"
                      rel="noreferrer"
                      className="font-medium break-words hover:underline hover:underline-offset-4"
                    >
                      {/* Break after the owner's "/" rather than inside a name; keep "#12" with the name. */}
                      {name.replace("/", "/\u200b")}&nbsp;#{review.pr_number}
                      <ExternalLink aria-hidden className="ml-1.5 inline size-3.5 align-[-2px] text-faint" />
                      <span className="sr-only">(opens GitHub in a new tab)</span>
                    </a>
                    <div className="mt-0.5 font-mono text-xs text-faint">
                      {shortSha(review.head_sha)}
                      {review.run > 1 && ` · run ${review.run}`}
                      <span className="md:hidden"> · {timeAgo(review.created_at)}</span>
                    </div>
                  </td>
                  <td className="hidden py-3.5 pr-4 text-muted-foreground md:table-cell">
                    <time dateTime={review.created_at} title={new Date(review.created_at).toLocaleString()}>
                      {timeAgo(review.created_at)}
                    </time>
                  </td>
                  <td className="py-3.5">
                    <div className="flex justify-end">
                      <ReviewChips status={review.status} counts={review.counts} />
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div className="mt-4.5 flex flex-wrap items-center gap-4">
        <p role="status" className="text-sm text-faint">
          Showing {items.length} {items.length === 1 ? "review" : "reviews"}
          {cursor ? "" : ", all loaded"}
        </p>
        {cursor && (
          <Button variant="outline" size="sm" onClick={loadMore} aria-disabled={loadingMore || undefined}>
            {loadingMore ? "Loading…" : "Load more"}
          </Button>
        )}
        {moreError && (
          <p role="alert" className="text-sm text-sev-critical">
            {moreError}
          </p>
        )}
      </div>
    </>
  );
}

function TableSkeleton() {
  return (
    <Loading>
      <Skeleton className="mb-4.5 h-[68px] lg:max-w-[880px]" />
      <Skeleton className="h-[360px]" />
    </Loading>
  );
}
