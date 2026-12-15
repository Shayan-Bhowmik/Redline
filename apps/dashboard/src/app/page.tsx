import Link from "next/link";

import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";

// Placeholder home page built only from design tokens and base components.
// The real landing page (smoke hero, sections) is ticket P5-09.
export default function Home() {
  return (
    <main className="mx-auto flex min-h-dvh max-w-[960px] flex-col items-center px-5 py-24 text-center sm:px-10">
      <Badge variant="glass">
        <span aria-hidden className="size-1.5 rounded-full bg-brand" />
        Review bot for infrastructure pull requests
      </Badge>
      <h1 className="mt-8 mb-6 font-display text-[44px]/[46px] tracking-[-0.5px] sm:text-hero">
        Catch risky infra <span className="text-white/55">before it</span> merges
      </h1>
      <p className="max-w-[540px] text-muted-foreground">
        Redline reads the changed lines of every pull request and comments right where the problem is.
      </p>
      <div className="mt-11 flex w-full flex-col gap-3.5 sm:w-auto sm:flex-row sm:gap-5">
        <Link href="/app" className={buttonVariants()}>
          Open the dashboard
        </Link>
        <Button variant="outline">See a review</Button>
      </div>

      <section className="mt-30 flex w-full flex-col items-center" aria-labelledby="tokens">
        <Badge>
          <span aria-hidden className="size-2 rounded-full border-2 border-brand" />
          Design system
        </Badge>
        <h2 id="tokens" className="title-fade mt-5 mb-3.5 font-display text-[40px]/[42px] tracking-[-0.5px] sm:text-section">
          Built from tokens
        </h2>
        <div className="mt-10 w-full rounded-card border border-white/5 bg-card p-8 pt-11 text-left shadow-card">
          <h3 className="font-display text-card-title font-medium">Severity chips</h3>
          <hr className="my-5" />
          <div className="flex flex-wrap gap-2">
            <Badge variant="critical">▲ Critical</Badge>
            <Badge variant="high">High</Badge>
            <Badge variant="medium">Medium</Badge>
            <Badge variant="low">Low</Badge>
            <Badge variant="ok">✓ Clean</Badge>
          </div>
          <p className="mt-5 font-mono text-code text-faint">TF001 · a1f3c9e · infra/storage.tf:14</p>
        </div>
      </section>
    </main>
  );
}
