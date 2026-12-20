import Link from "next/link";
import { Fragment } from "react";

import { Logo } from "@/components/logo";
import { SiteFooter } from "@/components/site-chrome";
import { StickyCta } from "@/components/sticky-cta";
import { HeroSmoke } from "@/components/smoke/hero-smoke";
import { Badge } from "@/components/ui/badge";
import { buttonVariants } from "@/components/ui/button";
import { COVERAGE, RULE_COUNT } from "@/lib/coverage";
import { cn } from "@/lib/utils";

const WATCH = ["hero-cta", "closing-cta"];
const HEADLINE = ["Catch", "risky", "infra", "before", "it", "merges"];
const TOOLS = ["Terraform", "GitHub Actions", "Dockerfiles", "Secrets", "Python"];
const STEPS = [
  {
    title: "Open a pull request",
    text: "Install the GitHub App on the repositories you choose. Every pull request that changes Terraform, a workflow, a Dockerfile or Python code starts a review.",
  },
  {
    title: "Rules check the diff",
    text: `${RULE_COUNT} rules read only the changed lines. Nothing in your repository is run, and values that look like secrets are masked before anything is stored.`,
  },
  {
    title: "Comments and a summary",
    text: "Each problem gets a comment on its line with a fix, plus one summary on the pull request. The dashboard keeps the history.",
  },
];

// Works with no backend: nothing on this page calls the API.
export default function Home() {
  return (
    <>
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:rounded-btn focus:bg-foreground focus:px-4 focus:py-2 focus:text-background">
        Skip to content
      </a>
      <header className="absolute inset-x-0 top-0 z-10">
        <div className="mx-auto flex h-20 max-w-[1200px] items-center justify-between px-5 sm:px-10">
          <Link href="/" aria-label="Redline home">
            <Logo />
          </Link>
          <nav aria-label="Main" className="flex items-center gap-2 sm:gap-6">
            <a href="#how" className="hidden h-11 items-center text-muted-foreground hover:text-foreground sm:flex">
              How it works
            </a>
            <Link href="/demo/" className="flex h-11 items-center text-muted-foreground hover:text-foreground">
              Demo
            </Link>
            <Link href="/login/" className={cn(buttonVariants({ variant: "outline", size: "sm" }), "glass")}>
              Sign in
            </Link>
          </nav>
        </div>
      </header>

      <main id="main">
        <section className="relative isolate flex min-h-dvh flex-col items-center justify-center px-5 pt-28 pb-16 text-center sm:px-10">
          <HeroSmoke />
          <Badge variant="glass">
            <span aria-hidden className="size-1.5 rounded-full bg-brand" />
            Review bot for infrastructure pull requests
          </Badge>
          <h1 className="mt-8 mb-6 max-w-[900px] font-display text-[44px]/[46px] tracking-[-0.5px] sm:text-hero">
            {HEADLINE.map((word, i) => (
              <Fragment key={word}>
                {i > 0 && " "}
                <span className={cn("word-in", (i === 3 || i === 4) && "text-white/55")} style={{ "--i": i } as React.CSSProperties}>
                  {word}
                </span>
              </Fragment>
            ))}
          </h1>
          <p className="max-w-[540px] text-muted-foreground">
            Redline reads the changed lines of every pull request and comments right where the problem is: open security groups,
            unpinned actions, leaked keys.
          </p>
          <div id="hero-cta" className="mt-11 flex w-full flex-col gap-3.5 sm:w-auto sm:flex-row sm:gap-5">
            <Link href="/login/" className={buttonVariants()}>
              Sign in with GitHub
            </Link>
            <a href="#review" className={buttonVariants({ variant: "outline" })}>
              See a review
            </a>
          </div>
          <ul aria-label="What Redline checks" className="mt-16 flex flex-wrap justify-center gap-x-8 gap-y-3 text-faint">
            {TOOLS.map((tool) => (
              <li key={tool}>{tool}</li>
            ))}
          </ul>
        </section>

        <Section id="review" eyebrow="An example review" title="Comments where it matters">
          <ReviewExample />
        </Section>

        <Section id="how" eyebrow="How it works" title="Three steps, no setup">
          <ol className="mx-auto flex max-w-[760px] flex-col gap-4.5">
            {STEPS.map((step, i) => (
              <li key={step.title} className="relative rounded-card border border-white/5 bg-card p-8 pt-11 shadow-card">
                <span aria-hidden className="absolute top-6 right-8 font-mono text-faint">
                  0{i + 1}
                </span>
                <h3 className="font-display text-card-title font-medium">
                  <span className="sr-only">Step {i + 1}: </span>
                  {step.title}
                </h3>
                <p className="mt-3 text-muted-foreground">{step.text}</p>
              </li>
            ))}
          </ol>
        </Section>

        <Section id="coverage" eyebrow="Coverage" title="What Redline checks today">
          <ul className="mx-auto grid max-w-[1100px] gap-4.5 sm:grid-cols-2 lg:grid-cols-3">
            {COVERAGE.map((c) => (
              <li key={c.family} className="rounded-card border border-white/5 bg-card p-8 shadow-card">
                <h3 className="font-display text-[26px]/[32px] font-medium">{c.family}</h3>
                <p className="mt-1 text-muted-foreground">{c.rules} rules</p>
                <ul className="mt-5 flex flex-col gap-2 font-mono text-code text-faint">
                  {c.examples.map((e) => (
                    <li key={e}>{e}</li>
                  ))}
                </ul>
              </li>
            ))}
          </ul>
        </Section>

        <section id="closing-cta" className="fade-up px-5 py-28 text-center sm:px-10">
          <h2 className="title-fade mx-auto max-w-[760px] font-display text-[40px]/[42px] tracking-[-0.5px] sm:text-section">
            Ready when your next pull request is
          </h2>
          <Link href="/login/" className={cn(buttonVariants(), "mt-10")}>
            Sign in with GitHub
          </Link>
        </section>
      </main>

      <SiteFooter />
      <StickyCta watch={WATCH} />
    </>
  );
}

function Section({ id, eyebrow, title, children }: { id: string; eyebrow: string; title: string; children: React.ReactNode }) {
  return (
    <section id={id} aria-labelledby={`${id}-title`} className="fade-up scroll-mt-8 px-5 py-24 sm:px-10">
      <div className="mb-12 flex flex-col items-center text-center">
        <Badge>
          <span aria-hidden className="size-2 rounded-full border-2 border-brand" />
          {eyebrow}
        </Badge>
        <h2 id={`${id}-title`} className="title-fade mt-5 font-display text-[40px]/[42px] tracking-[-0.5px] sm:text-section">
          {title}
        </h2>
      </div>
      {children}
    </section>
  );
}

const DIFF: Array<[number, "+" | " ", string]> = [
  [12, " ", 'resource "aws_s3_bucket_acl" "reports" {'],
  [13, " ", "  bucket = aws_s3_bucket.reports.id"],
  [14, "+", '  acl    = "public-read"'],
  [15, " ", "}"],
];

/** A review comment drawn in HTML (no screenshot), with TF003's real message and fix. */
function ReviewExample() {
  return (
    <figure className="mx-auto max-w-[860px] overflow-hidden rounded-card border border-white/5 bg-card shadow-card">
      <figcaption className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-6 py-4 font-mono text-code">
        <span>infra/storage.tf</span>
        <span className="text-faint">+1 −0</span>
      </figcaption>
      <pre tabIndex={0} aria-label="Changed lines of infra/storage.tf" className="overflow-x-auto py-3 font-mono text-code">
        {DIFF.map(([line, mark, text]) => (
          <span key={line} className={cn("flex pr-6", mark === "+" && "bg-ok/10")}>
            <span aria-hidden className="w-14 shrink-0 pr-4 text-right text-faint select-none">
              {line}
            </span>
            <span aria-hidden className="w-5 shrink-0 text-faint">
              {mark}
            </span>
            <span className="whitespace-pre">
              {mark === "+" && <span className="sr-only">Added: </span>}
              {text}
            </span>
          </span>
        ))}
      </pre>
      <div className="mx-4 mb-4 rounded-tile border border-border bg-surface-2 p-5 sm:mx-6 sm:mb-6">
        <div className="mb-3 flex flex-wrap items-center gap-2.5 text-sm">
          <span className="font-medium">redline</span>
          <Badge variant="high">high</Badge>
          <span className="font-mono text-faint">TF003 · line 14</span>
        </div>
        <p>
          S3 bucket ACL <code className="font-mono text-code">public-read</code> makes objects public.
        </p>
        <p className="mt-2 text-muted-foreground">
          Fix: use <code className="font-mono text-code">private</code> and grant access with IAM or bucket policies.
        </p>
      </div>
    </figure>
  );
}
