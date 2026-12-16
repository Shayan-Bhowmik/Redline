"use client";
import { ArrowLeft, ExternalLink } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useCallback } from "react";

import { ReviewChips } from "@/components/severity-chips";
import { EmptyState, ErrorState, Loading, Skeleton } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { api, type Schemas } from "@/lib/api/client";
import { shortSha, timeAgo } from "@/lib/format";
import { prLineUrl, pullUrl, reviewUrl } from "@/lib/github";
import { must, useLoad, type Load } from "@/lib/use-load";
import { cn } from "@/lib/utils";

type Detail = Schemas["ReviewDetail"];
type Finding = Schemas["FindingOut"];
type Context = Schemas["FindingContext"];
type Loaded = { review: Detail; links: Map<number, string> };

export default function ReviewDetailPage() {
  return (
    <Suspense fallback={<DetailSkeleton />}>
      <ReviewDetailRoute />
    </Suspense>
  );
}

function ReviewDetailRoute() {
  const id = Number(useSearchParams().get("id"));
  const loaded = useLoad(
    useCallback(async (): Promise<Loaded> => {
      if (!Number.isInteger(id) || id < 1) throw { detail: "no review was chosen" };
      const review = must(await api().GET("/reviews/{review_id}", { params: { path: { review_id: id } } }));
      const links = await Promise.all(
        review.findings.map(
          async (f) => [f.id, await prLineUrl(review.full_name, review.pr_number, f.file, f.line)] as const,
        ),
      );
      return { review, links: new Map(links) };
    }, [id]),
  );

  return (
    <>
      <Link href="/app/reviews/" className="mb-5 inline-flex h-11 items-center gap-2 text-muted-foreground hover:text-foreground">
        <ArrowLeft aria-hidden className="size-4" />
        Reviews
      </Link>
      {loaded.status === "loading" && <DetailSkeleton />}
      {loaded.status === "error" && (
        <>
          <h1 className="mb-6 font-display text-[36px]/[40px] sm:text-page">Review</h1>
          <ErrorState message={loaded.message} onRetry={loaded.retry} />
        </>
      )}
      {loaded.status === "ready" && <ReviewView review={loaded.data.review} links={loaded.data.links} />}
    </>
  );
}

function ReviewView({ review, links }: Loaded) {
  const name = review.full_name;
  return (
    <>
      <header className="mb-8">
        <h1 className="mb-3 font-display text-[32px]/[38px] break-words sm:text-page">
          {name.replace("/", "/​")}&nbsp;#{review.pr_number}
        </h1>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-muted-foreground">
          <span className="font-mono text-sm">
            {shortSha(review.head_sha)}
            {review.run > 1 && ` · run ${review.run}`}
          </span>
          <time dateTime={review.created_at} title={new Date(review.created_at).toLocaleString()}>
            {timeAgo(review.created_at)}
          </time>
          <ReviewChips status={review.status} counts={review.counts} />
          <a
            href={
              review.github_review_id
                ? reviewUrl(name, review.pr_number, review.github_review_id)
                : pullUrl(name, review.pr_number)
            }
            target="_blank"
            rel="noreferrer"
            className="inline-flex h-11 items-center gap-1.5 hover:text-foreground hover:underline hover:underline-offset-4"
          >
            {review.github_review_id ? "Review on GitHub" : "Pull request on GitHub"}
            <ExternalLink aria-hidden className="size-3.5" />
            <span className="sr-only">(opens in a new tab)</span>
          </a>
        </div>
      </header>

      <Findings review={review} links={links} />

      <section aria-labelledby="summary-title" className="mt-10">
        <h2 id="summary-title" className="mb-4 text-xl font-medium">
          Summary posted to GitHub
        </h2>
        {review.summary ? (
          <pre
            tabIndex={0}
            aria-label="Summary text"
            className="overflow-x-auto rounded-tile border border-white/5 bg-card p-5 font-mono text-sm/6 whitespace-pre-wrap break-words text-muted-foreground sm:p-6"
          >
            {review.summary}
          </pre>
        ) : (
          <EmptyState title="No summary to show">
            {review.status === "posted"
              ? "This review was posted before Redline kept a copy of its summary. It is still on GitHub."
              : "Nothing was posted for this review."}
          </EmptyState>
        )}
      </section>
    </>
  );
}

function Findings({ review, links }: Loaded) {
  const withLines = review.findings.some((f) => f.line);
  const context = useLoad(
    useCallback(async (): Promise<Map<number, Context>> => {
      if (!withLines) return new Map();
      const found = must(
        await api().GET("/reviews/{review_id}/context", { params: { path: { review_id: review.id } } }),
      );
      return new Map(found.map((c) => [c.finding_id, c]));
    }, [review.id, withLines]),
  );

  return (
    <section aria-labelledby="findings-title">
      <h2 id="findings-title" className="mb-4 text-xl font-medium">
        Findings ({review.findings.length})
      </h2>
      {review.findings.length === 0 ? (
        <EmptyState title="No findings">
          {review.status === "posted" ? "Redline found no issues on the changed lines." : "This review has no stored findings."}
        </EmptyState>
      ) : (
        <>
          {context.status === "error" && (
            <div role="alert" className="mb-4 flex flex-wrap items-center gap-3 text-sm text-muted-foreground">
              {context.message}
              <Button variant="outline" size="sm" onClick={context.retry}>
                Try again
              </Button>
            </div>
          )}
          <ol className="flex flex-col gap-4">
            {review.findings.map((finding) => (
              <li key={finding.id}>
                <FindingCard finding={finding} link={links.get(finding.id) ?? pullUrl(review.full_name, review.pr_number)} context={context} />
              </li>
            ))}
          </ol>
        </>
      )}
    </section>
  );
}

function FindingCard({ finding, link, context }: { finding: Finding; link: string; context: Load<Map<number, Context>> }) {
  const where = finding.line ? `${finding.file}:${finding.line}` : finding.file;
  return (
    <article aria-label={`${finding.rule_id} in ${where}`} className="rounded-tile border border-white/5 bg-card p-5 sm:p-6">
      <div className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-2">
        <Badge variant={finding.severity === "info" ? "low" : (finding.severity as "critical" | "high" | "medium" | "low")}>
          {finding.severity === "critical" && <span aria-hidden>▲</span>}
          {finding.severity}
        </Badge>
        <span className="font-mono text-sm">{finding.rule_id}</span>
        <a
          href={link}
          target="_blank"
          rel="noreferrer"
          className="inline-flex min-h-11 items-center gap-1.5 font-mono text-sm break-all text-muted-foreground hover:text-foreground hover:underline hover:underline-offset-4"
        >
          {where}
          <ExternalLink aria-hidden className="size-3.5 shrink-0" />
          <span className="sr-only">(open this line in the pull request on GitHub, new tab)</span>
        </a>
      </div>
      <p className="break-words">{finding.message}</p>
      {finding.suggestion && <p className="mt-2 break-words text-muted-foreground">Fix: {finding.suggestion}</p>}
      {finding.line && <Code line={finding.line} context={context} id={finding.id} where={where} />}
    </article>
  );
}

function Code({ line, context, id, where }: { line: number; context: Load<Map<number, Context>>; id: number; where: string }) {
  if (context.status === "loading") {
    return (
      <Loading>
        <Skeleton className="mt-4 h-[132px]" />
      </Loading>
    );
  }
  if (context.status === "error") return null; // said once above the list
  const code = context.data.get(id);
  if (!code) {
    return <p className="mt-4 text-sm text-faint">No code to show: the file is gone from this commit, or too large.</p>;
  }
  return (
    <pre
      tabIndex={0}
      aria-label={`Code around ${where}`}
      className="mt-4 overflow-x-auto rounded-[12px] border border-border bg-background py-3 font-mono text-[13px]/6"
    >
      <code>
        {code.lines.map((text, i) => {
          const number = code.start_line + i;
          const flagged = number === line;
          return (
            <span
              key={number}
              className={cn("flex border-l-2 border-transparent pr-4", flagged && "border-brand bg-brand/10")}
            >
              <span aria-hidden className="w-12 shrink-0 pr-4 text-right text-faint select-none">
                {number}
              </span>
              <span className="whitespace-pre">
                {flagged && <span className="sr-only">Flagged line {number}: </span>}
                {text || " "}
              </span>
            </span>
          );
        })}
      </code>
    </pre>
  );
}

function DetailSkeleton() {
  return (
    <Loading>
      <Skeleton className="mb-3 h-10 w-2/3" />
      <Skeleton className="mb-8 h-6 w-1/2" />
      <Skeleton className="mb-4 h-48" />
      <Skeleton className="h-48" />
    </Loading>
  );
}
