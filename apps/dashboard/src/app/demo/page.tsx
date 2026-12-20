import type { Metadata } from "next";
import Link from "next/link";

import { Logo } from "@/components/logo";
import { SiteFooter } from "@/components/site-chrome";
import { Badge } from "@/components/ui/badge";
import { buttonVariants } from "@/components/ui/button";
import demos from "@/data/demo-reviews.json";
import { REPO_URL } from "@/lib/site";
import { cn } from "@/lib/utils";

export const metadata: Metadata = {
  title: "Demo",
  description: "Four example pull requests and the reviews Redline posted on them. Works even when the server is asleep.",
};

const SANDBOX_URL = "https://github.com/Shayan-Bhowmik/redline-sandbox/pull";
const TITLES: Record<string, string> = {
  "terraform-network": "Terraform network",
  "iam-policy": "IAM policy",
  workflow: "GitHub Actions workflow",
  dockerfile: "Dockerfile",
};
const SEVERITY_BADGES = ["critical", "high", "medium", "low"] as const;

type Demo = (typeof demos)[number];
type DemoFile = Demo["files"][number];

// Static on purpose (P8-06): no API call, so this page tells the story when the backend is down.
// The data is generated from sandbox/demos by apps/backend/scripts/export_demo.py.
export default function DemoPage() {
  return (
    <>
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:rounded-btn focus:bg-foreground focus:px-4 focus:py-2 focus:text-background">
        Skip to content
      </a>
      <header className="mx-auto flex h-20 max-w-[1200px] items-center justify-between px-5 sm:px-10">
        <Link href="/" aria-label="Redline home">
          <Logo />
        </Link>
        <Link href="/login/" className={buttonVariants({ variant: "outline", size: "sm" })}>
          Sign in
        </Link>
      </header>

      <main id="main" className="mx-auto max-w-[900px] px-5 pt-12 pb-24 sm:px-10">
        <h1 className="title-fade font-display text-page">See a review</h1>
        <p className="mt-6 text-muted-foreground">
          Four example pull requests in the public{" "}
          <a href={SANDBOX_URL.replace(/\/pull$/, "")} className="text-foreground underline underline-offset-4">
            redline-sandbox
          </a>{" "}
          repository, each with the comments and summary Redline posted on it. This page is a static copy made by the same
          rules, so it works even when the server is asleep or down.
        </p>
        <nav aria-label="Demo pull requests" className="mt-8 flex flex-wrap gap-3">
          {demos.map((d) => (
            <a key={d.folder} href={`#${d.folder}`} className={buttonVariants({ variant: "outline", size: "sm" })}>
              {TITLES[d.folder]}
            </a>
          ))}
        </nav>

        {demos.map((d) => (
          <DemoReview key={d.folder} demo={d} />
        ))}

        <section aria-labelledby="how-title" className="mt-20">
          <h2 id="how-title" className="font-display text-[28px]/[34px] font-medium">
            How it works
          </h2>
          <ol className="mt-5 flex list-decimal flex-col gap-3 pl-5 text-muted-foreground">
            <li>GitHub sends a signed webhook when a pull request is opened or updated.</li>
            <li>The API checks the signature and queues a job; a worker reads only the changed files.</li>
            <li>Rules parse each file (nothing is run), keep findings on changed lines and mask secrets.</li>
            <li>Redline posts one review with inline comments and a summary, and keeps it for the dashboard.</li>
          </ol>
          <p className="mt-5 text-muted-foreground">
            The architecture diagram and source are on{" "}
            <a href={`${REPO_URL}#how-it-works`} className="text-foreground underline underline-offset-4">
              GitHub
            </a>
            .
          </p>
        </section>
      </main>
      <SiteFooter />
    </>
  );
}

function DemoReview({ demo }: { demo: Demo }) {
  const comments = demo.files.reduce((n, f) => n + f.comments.length, 0);
  return (
    <section id={demo.folder} aria-labelledby={`${demo.folder}-title`} className="mt-16 scroll-mt-8">
      <div className="mb-5 flex flex-wrap items-baseline justify-between gap-x-6 gap-y-2">
        <h2 id={`${demo.folder}-title`} className="font-display text-[28px]/[34px] font-medium">
          {TITLES[demo.folder]}
        </h2>
        <a href={`${SANDBOX_URL}/${demo.pr}`} className="inline-flex h-11 items-center text-muted-foreground underline underline-offset-4 hover:text-foreground">
          Pull request #{demo.pr} on GitHub
        </a>
      </div>
      <p className="mb-5 text-muted-foreground">{comments} comments on the changed lines.</p>
      {demo.files.map((file) => (
        <FileReview key={file.path} file={file} />
      ))}
      <details className="mt-4 rounded-tile border border-white/5 bg-card">
        <summary className="flex min-h-11 cursor-pointer items-center px-5 font-medium">Summary posted to GitHub</summary>
        <pre className="overflow-x-auto px-5 pb-5 font-mono text-sm/6 whitespace-pre-wrap break-words text-muted-foreground">
          {demo.summary}
        </pre>
      </details>
    </section>
  );
}

function FileReview({ file }: { file: DemoFile }) {
  return (
    <figure className="overflow-hidden rounded-card border border-white/5 bg-card shadow-card">
      <figcaption className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-5 py-4 font-mono text-code">
        <span className="break-all">{file.path}</span>
        <span className="text-faint">
          +{file.lines.length} −0
        </span>
      </figcaption>
      <div className="py-3 font-mono text-code">
        {file.lines.map((text, i) => {
          const line = i + 1;
          const here = file.comments.filter((c) => c.line === line);
          return (
            <div key={line}>
              <div className={cn("flex overflow-x-auto pr-5", here.length > 0 && "bg-brand/10")}>
                <span aria-hidden className="w-12 shrink-0 pr-4 text-right text-faint select-none">
                  {line}
                </span>
                <span className="whitespace-pre">{text || " "}</span>
              </div>
              {here.map((c) => (
                <Comment key={`${c.rule}-${c.message}`} comment={c} />
              ))}
            </div>
          );
        })}
      </div>
    </figure>
  );
}

function Comment({ comment }: { comment: DemoFile["comments"][number] }) {
  const variant = SEVERITY_BADGES.find((s) => s === comment.severity);
  return (
    <div role="note" aria-label={`${comment.rule}, ${comment.severity}, line ${comment.line}`} className="mx-3 my-3 rounded-tile border border-border bg-surface-2 p-4 font-sans text-body sm:mx-5">
      <div className="mb-2 flex flex-wrap items-center gap-2.5 text-sm">
        <span className="font-medium">redline</span>
        <Badge variant={variant}>{comment.severity}</Badge>
        <span className="font-mono text-faint">
          {comment.rule} · line {comment.line}
        </span>
      </div>
      <p className="break-words">{withCode(comment.message)}</p>
      {comment.suggestion && <p className="mt-2 break-words text-muted-foreground">{withCode(comment.suggestion)}</p>}
    </div>
  );
}

/** `name` in a rule message as code, the way GitHub shows the posted comment. */
function withCode(text: string) {
  return text.split("`").map((part, i) =>
    i % 2 ? (
      <code key={i} className="font-mono text-code">
        {part}
      </code>
    ) : (
      part
    ),
  );
}
